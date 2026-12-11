package safewrites

// The Go library's own tests: the same cases as the Python library's tests (cases.json, beside this), the same answers.
// A copy of the template, kept in step with it: never edit it here.

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type cases struct {
	Cases []struct {
		Name    string  `json:"name"`
		Method  *string `json:"method"`
		Allowed *string `json:"allowed"`
		Process bool    `json:"process"`
		Strict  bool    `json:"strict"`
		Breach  bool    `json:"breach"`
		Refused bool    `json:"refused"`
	} `json:"cases"`
	AllowErrors []struct {
		Name string `json:"name"`
		Kind string `json:"kind"`
		Why  string `json:"why"`
	} `json:"allow_errors"`
}

func read(t *testing.T) cases {
	t.Helper()
	raw, err := os.ReadFile("cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var c cases
	if err := json.Unmarshal(raw, &c); err != nil {
		t.Fatal(err)
	}
	if len(c.Cases) == 0 || len(c.AllowErrors) == 0 {
		t.Fatal("cases.json has no cases")
	}
	return c
}

func strict(t *testing.T, on bool) {
	t.Helper()
	v := ""
	if on {
		v = "1"
	}
	t.Setenv("SAFEWRITES_STRICT", v)
	t.Setenv("SAFEWRITES_LOG", "")
}

func TestEachCaseIsHeldAsItSays(t *testing.T) {
	for _, c := range read(t).Cases {
		t.Run(c.Name, func(t *testing.T) {
			strict(t, c.Strict)
			Forget()
			ctx := context.Background()
			if c.Method != nil {
				ctx = With(ctx, *c.Method, "/a/page?with=a+query")
			}
			if c.Allowed != nil {
				ctx = MustAllow(ctx, *c.Allowed, "a reason long enough to be one")
			}
			ran := false
			var err error
			if c.Process {
				if err = CheckProcess(ctx, "git status"); err == nil {
					ran = true
				}
			} else {
				err = Do(ctx, "settings", func() error { ran = true; return nil })
			}
			if got := len(Breaches()) == 1; got != c.Breach {
				t.Errorf("breach: %v, where the case says %v (%v)", got, c.Breach, Breaches())
			}
			if got := errors.Is(err, ErrWriteDuringRead); got != c.Refused || ran == c.Refused {
				t.Errorf("refused: %v (ran: %v), where the case says %v", got, ran, c.Refused)
			}
			if c.Breach && Breaches()[0].Path != "/a/page" {
				t.Errorf("the breach's path is %q, where the query is left off", Breaches()[0].Path)
			}
		})
	}
}

func TestWhatCannotBeAllowedIsRefused(t *testing.T) {
	for _, c := range read(t).AllowErrors {
		if _, err := Allow(context.Background(), c.Kind, c.Why); err == nil {
			t.Errorf("%s: Allow(%q, %q) was taken", c.Name, c.Kind, c.Why)
		}
	}
}

func TestAGoroutineAnsweringAReadIsGuarded(t *testing.T) {
	strict(t, true)
	Forget()
	var inside, let, apart error
	h := Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		inside = Guard("a file written", "/data/settings.json")
		let = Allowed("cache", "the page's own cache, thrown away", func() error { return Guard("a file written", "/cache/page") })
		done := make(chan error)
		go func() { done <- Guard("a file written", "/data/later") }() // (a goroutine of its own: no request with it)
		apart = <-done
	}))
	for method, refused := range map[string]bool{"GET": true, "HEAD": true, "POST": false} {
		inside = nil
		h.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(method, "/page", nil))
		if got := errors.Is(inside, ErrWriteDuringRead); got != refused || let != nil || apart != nil {
			t.Errorf("%s: refused %v (where %v), allowed: %v, apart: %v", method, got, refused, let, apart)
		}
	}
	if err := Guard("a file written", "/data/own"); err != nil || readsNow.Load() != 0 { // (nothing answered: the server's own work)
		t.Errorf("with nothing answered: %v, %d reads still counted", err, readsNow.Load())
	}
	if err := Allowed("anything", "a reason long enough to be one", func() error { t.Error("run"); return nil }); err == nil {
		t.Error("a kind there isn't was allowed")
	}
	if len(Breaches()) != 2 {
		t.Errorf("breaches: %v", Breaches())
	}
	var ran, both, wrong error
	Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ran = GuardProcess("git commit")
		_ = Allowed("read", "git asked what is there: it only reads", func() error {
			wrong = Guard("a file written", "/data/settings.json") // (let run a command, it writes instead)
			return Allowed("cache", "what git said, kept to answer faster", func() error {
				both = errors.Join(GuardProcess("git status"), Guard("a file written", "/cache/status")) // (one inside another lets both)
				return nil
			})
		})
	})).ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", "/page", nil))
	if !errors.Is(ran, ErrWriteDuringRead) || !errors.Is(wrong, ErrWriteDuringRead) || both != nil {
		t.Errorf("a process: %v, a write let only run a command: %v, both let: %v", ran, wrong, both)
	}
}

func TestTheMiddlewareSaysTheRequestAndABreachIsKept(t *testing.T) {
	strict(t, true)
	kept := filepath.Join(t.TempDir(), "kept")
	t.Setenv("SAFEWRITES_LOG", kept)
	Forget()
	h := Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if err := Check(MustAllow(r.Context(), "log", "the access log, appended to"), "a file opened to write", "/var/log/access"); err != nil {
			t.Errorf("an allowed write was refused: %v", err)
		}
		if err := Check(r.Context(), "a file opened to write", "/data/settings.json"); err != nil {
			http.Error(w, err.Error(), 500)
		}
	}))
	for method, want := range map[string]int{"GET": 500, "POST": 200} {
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest(method, "/save?x=1", nil))
		if w.Code != want {
			t.Errorf("%s answered %d, where %d", method, w.Code, want)
		}
	}
	raw, err := os.ReadFile(kept)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	if len(lines) != 2 || !strings.Contains(lines[0], `"allowed":"log"`) || !strings.Contains(lines[1], `"write":"a file opened to write"`) || !strings.Contains(lines[1], `"path":"/save"`) {
		t.Errorf("kept: %q", lines)
	}
}

func TestReadingSaysARequestThatOnlyReads(t *testing.T) {
	if Reading(context.Background()) {
		t.Error("no request at all was said to be reading")
	}
	for method, want := range map[string]bool{"GET": true, "HEAD": true, "POST": false} {
		var got bool
		Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { got = Reading(r.Context()) })).
			ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(method, "/page", nil))
		if got != want {
			t.Errorf("%s: reading %v, where %v", method, got, want)
		}
	}
}
