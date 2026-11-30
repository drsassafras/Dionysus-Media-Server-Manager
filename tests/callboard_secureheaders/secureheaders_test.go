package secureheaders

// The Go library's own tests: the same cases as the Python library's tests (cases.json, beside this), the same answers.
// A copy of the template, kept in step with it: never edit it here.

import (
	"encoding/json"
	"net/http"
	"os"
	"reflect"
	"sort"
	"testing"
)

type cases struct {
	Built []struct {
		Name    string `json:"name"`
		Options struct {
			Nonce    string   `json:"nonce"`
			Script   []string `json:"script"`
			Style    []string `json:"style"`
			Img      []string `json:"img"`
			Font     []string `json:"font"`
			Connect  []string `json:"connect"`
			Media    []string `json:"media"`
			Manifest []string `json:"manifest"`
			Worker   []string `json:"worker"`
			Form     string   `json:"form"`
			Policies []string `json:"policies"`
			Cache    string   `json:"cache"`
			Allow    []string `json:"allow"`
		} `json:"options"`
		CSP   string `json:"csp"`
		Error bool   `json:"error"`
	} `json:"built"`
	Held []struct {
		Name     string             `json:"name"`
		Set      map[string]*string `json:"set"`
		Problems []string           `json:"problems"`
	} `json:"held"`
}

func read(t *testing.T) cases {
	t.Helper()
	src, err := os.ReadFile("cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var c cases
	if err := json.Unmarshal(src, &c); err != nil {
		t.Fatal(err)
	}
	if len(c.Built) == 0 || len(c.Held) == 0 {
		t.Fatal("cases.json: no cases")
	}
	return c
}

func TestWhatIsBuiltIsWhatTheCasesSay(t *testing.T) {
	for _, c := range read(t).Built {
		o := c.Options
		opts := Options{Nonce: o.Nonce, Script: o.Script, Style: o.Style, Img: o.Img, Font: o.Font, Connect: o.Connect, Media: o.Media,
			Manifest: o.Manifest, Worker: o.Worker, Form: o.Form, Policies: o.Policies, Cache: o.Cache, Allow: o.Allow}
		got, err := Build(opts)
		if c.Error {
			if err == nil {
				t.Errorf("%s: built, where the standard doesn't take it", c.Name)
			}
			continue
		}
		if err != nil {
			t.Errorf("%s: %v", c.Name, err)
			continue
		}
		h := http.Header{}
		for _, kv := range got {
			h.Add(kv[0], kv[1])
		}
		if h.Get("Content-Security-Policy") != c.CSP {
			t.Errorf("%s: Content-Security-Policy\n got %s\nwant %s", c.Name, h.Get("Content-Security-Policy"), c.CSP)
		}
		if CSP(opts) != c.CSP {
			t.Errorf("%s: CSP() isn't Headers()'", c.Name)
		}
		if found := Problems(h); len(found) != 0 { // (what's built is always held to the standard)
			t.Errorf("%s: what's built isn't held to the standard: %v", c.Name, found)
		}
	}
}

func TestEachCaseIsHeldAsItSays(t *testing.T) {
	for _, c := range read(t).Held {
		h := http.Header{}
		Set(h, Options{})
		for k, v := range c.Set {
			h.Del(k)
			if v != nil {
				h.Set(k, *v)
			}
		}
		seen := map[string]bool{}
		for _, p := range Problems(h) {
			seen[p.Check] = true
		}
		got := []string{}
		for k := range seen {
			got = append(got, k)
		}
		sort.Strings(got)
		want := append([]string{}, c.Problems...)
		sort.Strings(want)
		if !reflect.DeepEqual(got, want) {
			t.Errorf("%s: found %v, the case says %v (%v)", c.Name, got, want, Problems(h))
		}
	}
}

func TestALooseValueIsNeverSent(t *testing.T) {
	defer func() {
		if recover() == nil {
			t.Error("Headers sent 'unsafe-inline'")
		}
	}()
	Headers(Options{Style: []string{"'unsafe-inline'"}})
}

func TestAHeaderSentTwiceIsSaid(t *testing.T) {
	h := http.Header{}
	Set(h, Options{})
	h.Add("Content-Security-Policy", "default-src 'self'")
	found := Problems(h)
	if len(found) != 1 || found[0].Check != "csp_strict" {
		t.Errorf("a second Content-Security-Policy: %v", found)
	}
	if len(Checks) != 5 {
		t.Errorf("Checks: %v", Checks)
	}
}
