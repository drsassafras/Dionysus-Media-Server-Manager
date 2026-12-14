package routes

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"
)

type oneCase struct {
	Name, Method, Target, Type, Sent string
	Length                           *int64
	Status                           int
	Why, Entry, Rest                 string
	Query                            map[string]any
	Body                             any
}

type allCases struct {
	Table     json.RawMessage
	Cases     []oneCase
	BadTables []struct {
		Name  string
		Table json.RawMessage
	} `json:"bad_tables"`
}

func cases(t *testing.T) allCases {
	raw, err := os.ReadFile("cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var all allCases
	if err := json.Unmarshal(raw, &all); err != nil {
		t.Fatal(err)
	}
	return all
}

func plainJSON(t *testing.T, v any) any {
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	json.Unmarshal(raw, &out)
	return out
}

// Each case of cases.json is answered as it says (what routes.py is held to as well).
func TestEachCaseIsAnsweredAsItSays(t *testing.T) {
	all := cases(t)
	table, err := Load(all.Table)
	if err != nil {
		t.Fatal(err)
	}
	if len(all.Cases) < 50 {
		t.Fatalf("only %d cases", len(all.Cases))
	}
	for _, c := range all.Cases {
		length := int64(-1)
		if c.Length != nil {
			length = *c.Length
		}
		asked, no := table.Ask(c.Method, c.Target, length, c.Type, func(n int64) []byte {
			raw := []byte(c.Sent)
			if int64(len(raw)) > n {
				raw = raw[:n]
			}
			return raw
		})
		if no != nil {
			if no.Status != c.Status || no.Why != c.Why {
				t.Errorf("%s: refused %d %q, want %d %q", c.Name, no.Status, no.Why, c.Status, c.Why)
			}
			continue
		}
		if c.Status != 200 {
			t.Errorf("%s: let through, want %d %q", c.Name, c.Status, c.Why)
			continue
		}
		var body any
		if asked.Body != nil {
			body = asked.Body
		} else if e, _ := table.entry(c.Method, strings.SplitN(c.Target, "?", 2)[0]); e != nil && e.Any {
			body = string(asked.Raw)
		}
		if asked.Entry != c.Entry || asked.Rest != c.Rest || !reflect.DeepEqual(plainJSON(t, asked.Query), plainJSON(t, c.Query)) || !reflect.DeepEqual(plainJSON(t, body), plainJSON(t, c.Body)) {
			t.Errorf("%s: asked %q %v %v %q, want %q %v %v %q", c.Name, asked.Entry, asked.Query, body, asked.Rest, c.Entry, c.Query, c.Body, c.Rest)
		}
	}
	for _, bad := range all.BadTables {
		if _, err := Load(bad.Table); err == nil {
			t.Errorf("%s: loaded", bad.Name)
		}
	}
}

// The door in front of a handler: what's declared reaches it, checked, its body still there to read; what isn't is
// answered at the door, the app's own way where it has one; and only reported where the door is told to.
func TestTheDoorInFrontOfAHandler(t *testing.T) {
	table := MustLoad(cases(t).Table)
	var got *Asked
	var read string
	inner := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		got = From(r)
		raw, _ := io.ReadAll(r.Body)
		read = string(raw)
		w.WriteHeader(204)
	})
	ask := func(h http.Handler, method, target, body string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, target, strings.NewReader(body))
		if body != "" {
			req.Header.Set("Content-Type", "application/json")
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}
	door := table.Middleware(inner, Options{})
	if w := ask(door, "POST", "/api/settings", `{"mode": "a", "count": 3}`); w.Code != 204 || got.Body["count"] != int64(3) || read != `{"mode": "a", "count": 3}` {
		t.Errorf("a declared request: %d %v %q", w.Code, got, read)
	}
	got = nil
	if w := ask(door, "POST", "/api/settings", `{"mode": "a", "admin": true}`); w.Code != 400 || got != nil || !strings.Contains(w.Body.String(), "isn't declared") || strings.Contains(w.Body.String(), "admin") {
		t.Errorf("a field that isn't declared: %d %v %s", w.Code, got, w.Body)
	}
	if w := ask(door, "GET", "/nope", ""); w.Code != 404 || got != nil {
		t.Errorf("no such route: %d", w.Code)
	}
	own := table.Middleware(inner, Options{Refused: func(w http.ResponseWriter, _ *http.Request, status int, why string) {
		w.Header().Set("X-Own", why)
		w.WriteHeader(status)
	}})
	if w := ask(own, "GET", "/nope", ""); w.Code != 404 || w.Header().Get("X-Own") != "no such route" {
		t.Errorf("answered the app's own way: %d %v", w.Code, w.Header())
	}
	// a body past its limit: refused, and what was sent read and dropped first, so the answer reaches who sent it
	small := MustLoad([]byte(`{"POST /up": {"body": "any", "max": 10}}`)).Middleware(inner, Options{})
	sent := strings.NewReader(strings.Repeat("x", 300000))
	req := httptest.NewRequest("POST", "/up", sent)
	w := httptest.NewRecorder()
	small.ServeHTTP(w, req)
	if w.Code != 413 || sent.Len() != 0 {
		t.Errorf("a body past its limit: %d, %d bytes of it left unread", w.Code, sent.Len())
	}
	kept := t.TempDir() + "/routes.log"
	t.Setenv("ROUTES_LOG", kept)
	report := table.Middleware(inner, Options{Report: true})
	if w := ask(report, "GET", "/nope", ""); w.Code != 204 || got == nil {
		t.Errorf("only reporting: %d", w.Code)
	}
	if raw, _ := os.ReadFile(kept); !strings.Contains(string(raw), `"refused":false`) || !strings.Contains(string(raw), `"why":"no such route"`) {
		t.Errorf("what was reported: %s", raw)
	}
	if w := ask(report, "POST", "/api/settings", `{"mode": "a", "admin": true}`); w.Code != 204 || read != `{"mode": "a", "admin": true}` {
		t.Errorf("only reporting, the body still there to read: %d %q", w.Code, read)
	}
	t.Setenv("ROUTES_REFUSE", "1")
	if w := ask(report, "GET", "/nope", ""); w.Code != 404 {
		t.Errorf("told to refuse whatever the code says: %d", w.Code)
	}
	if n := len(table.Listing()); n != 8 || table.Listing()[0].Route != "GET /" {
		t.Errorf("the listing: %d %v", n, table.Listing())
	}
}

// How often a client asks: so many at once, so many more each second after, then 429 with Retry-After; another route
// and another client counted apart; time lets it on again; the table's "limit" says how many, and one that isn't is an error.
func TestAClientThatAsksTooOftenIsSlowed(t *testing.T) {
	table := MustLoad([]byte(`{"limit": {"burst": 3, "per_second": 2}, "routes": {"GET /a": {}, "GET /b": {}, "GET /f/*": {}}}`))
	now := time.Unix(100, 0)
	table.Clock = func() time.Time { return now }
	for i := 0; i < 3; i++ {
		if w := table.Wait("192.0.2.1", "GET", "/a?x=1"); w != 0 {
			t.Fatalf("within the burst: %v", w)
		}
	}
	if w := table.Wait("192.0.2.1", "GET", "/a"); w != 500*time.Millisecond {
		t.Errorf("past the burst: %v", w)
	}
	if table.Wait("192.0.2.1", "GET", "/b") != 0 || table.Wait("192.0.2.2", "GET", "/a") != 0 {
		t.Errorf("another route, another client: counted apart")
	}
	now = now.Add(500 * time.Millisecond)
	if table.Wait("192.0.2.1", "GET", "/a") != 0 || table.Wait("192.0.2.1", "GET", "/a") == 0 {
		t.Errorf("half a second on: one more, and no more")
	}
	for i := 0; i < 4; i++ {
		if table.Wait("192.0.2.3", "GET", fmt.Sprintf("/f/%d.js", i)) != 0 {
			t.Errorf("each file under a /* route: its own count")
		}
	}
	if MustLoad([]byte(`{"GET /a": {}}`)).limit.burst != Burst {
		t.Errorf("no limit said: Burst")
	}
	for _, bad := range []string{`{"burst": 0}`, `{"per_second": 0}`, `{"burst": 1.5}`, `{"burst": true}`, `{"rate": 3}`, `[]`, `"fast"`} {
		if _, err := Load([]byte(`{"limit": ` + bad + `, "routes": {}}`)); err == nil {
			t.Errorf("a limit that isn't one: %s", bad)
		}
	}
	if _, err := Load([]byte(`{"routes": {}, "other": 1}`)); err == nil {
		t.Errorf("a table that says more than routes and limit")
	}
	door := MustLoad([]byte(`{"limit": {"burst": 2, "per_second": 0.01}, "routes": {"GET /a": {}}}`)).Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(204) }), Options{})
	var codes []int
	var again string
	for i := 0; i < 3; i++ {
		w := httptest.NewRecorder()
		door.ServeHTTP(w, httptest.NewRequest("GET", "/a", nil))
		codes = append(codes, w.Code)
		again = w.Header().Get("Retry-After")
	}
	if fmt.Sprint(codes) != "[204 204 429]" || again == "" || again == "0" {
		t.Errorf("at the door: %v, Retry-After %q", codes, again)
	}
}

func TestARefusalSaysWhyAsItsError(t *testing.T) {
	_, no := MustLoad([]byte(`{"GET /page": {}}`)).Ask("GET", "/nope", 0, "", nil)
	var err error = no
	if no == nil || no.Status != 404 || err.Error() != "no such route" {
		t.Errorf("refused: %v", no)
	}
}
