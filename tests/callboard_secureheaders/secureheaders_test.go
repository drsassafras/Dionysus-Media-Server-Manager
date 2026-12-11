package secureheaders

// The Go library's own tests: the same cases as the Python library's tests (cases.json, beside this), the same answers.
// A copy of the template, kept in step with it: never edit it here.

import (
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"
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
			HTTPS    bool     `json:"https"`
			Page     bool     `json:"page"`
		} `json:"options"`
		CSP   string `json:"csp"`
		Error bool   `json:"error"`
	} `json:"built"`
	Held []struct {
		Name     string             `json:"name"`
		HTTPS    bool               `json:"https"`
		Set      map[string]*string `json:"set"`
		Problems []string           `json:"problems"`
	} `json:"held"`
	NotSent  [][4]*string `json:"not_sent"`
	Reported []struct {
		Name string  `json:"name"`
		Body string  `json:"body"`
		Line *string `json:"line"`
	} `json:"reported"`
	Integrity []struct {
		Name string `json:"name"`
		Body string `json:"body"`
		Hash string `json:"hash"`
	} `json:"integrity"`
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
			Manifest: o.Manifest, Worker: o.Worker, Form: o.Form, Policies: o.Policies, Cache: o.Cache, Allow: o.Allow, HTTPS: o.HTTPS, Page: o.Page}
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
		if o.Page { // (what it's sent with: a page's type, or an answer's)
			h.Set("Content-Type", "text/html; charset=utf-8")
		} else {
			h.Set("Content-Type", "application/json")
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
		h := http.Header{} // (a page's headers, as the library builds them)
		Set(h, Options{Page: true})
		h.Set("Content-Type", "text/html; charset=utf-8")
		for k, v := range c.Set {
			h.Del(k)
			if v != nil {
				h.Set(k, *v)
			}
		}
		seen := map[string]bool{}
		for _, p := range ProblemsOver(h, c.HTTPS) {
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

func TestAFilesIntegrityIsItsBytesHashAndFollowsTheFile(t *testing.T) {
	c := read(t)
	if len(c.Integrity) < 2 {
		t.Fatal("cases.json: no integrity cases")
	}
	path := filepath.Join(t.TempDir(), "a.js")
	for i, k := range c.Integrity {
		if got := IntegrityOf([]byte(k.Body)); got != k.Hash {
			t.Errorf("%s: %s, the case says %s", k.Name, got, k.Hash)
		}
		if err := os.WriteFile(path, []byte(k.Body), 0o600); err != nil {
			t.Fatal(err)
		}
		when := time.Unix(int64(1000+i), 0) // (each written at a time of its own: a file written again is read again)
		if err := os.Chtimes(path, when, when); err != nil {
			t.Fatal(err)
		}
		if got, err := Integrity(path); err != nil || got != k.Hash {
			t.Errorf("%s: Integrity %s (%v), the case says %s", k.Name, got, err, k.Hash)
		}
	}
	if _, err := Integrity(filepath.Join(t.TempDir(), "none.js")); err == nil {
		t.Error("a file that isn't there has an integrity hash")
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
	if len(Checks) != 9 {
		t.Errorf("Checks: %v", Checks)
	}
}

func TestAReportIsOneSafeLineOrNothing(t *testing.T) {
	c := read(t)
	if len(c.Reported) == 0 {
		t.Fatal("cases.json: no reports")
	}
	for _, r := range c.Reported {
		line, ok := Reported([]byte(r.Body))
		if ok != (r.Line != nil) || (ok && line != *r.Line) {
			t.Errorf("%s: %q, %v", r.Name, line, ok)
		}
	}
	if _, ok := Reported([]byte{0xff, 0xfe}); ok {
		t.Error("bytes that aren't text taken as a report")
	}
	if _, ok := Reported(append([]byte(`{"csp-report": {"effective-directive": "img-src", "blocked-uri": "`), append(make([]byte, ReportMax), '"', '}', '}')...)); ok {
		t.Error("a body past ReportMax taken as a report")
	}
}

func TestReportsPastTheLimitAreCountedNotLogged(t *testing.T) {
	now := time.Unix(0, 0)
	r := &ReportsTaker{Most: 2, Every: time.Minute, Clock: func() time.Time { return now }}
	body := []byte(`{"csp-report": {"effective-directive": "img-src", "blocked-uri": "inline"}}`)
	for i, want := range []string{"img-src stopped inline", "img-src stopped inline", "", ""} {
		if line, _ := r.Take(body); line != want {
			t.Errorf("report %d: %q", i+1, line)
		}
	}
	if _, ok := r.Take([]byte("{bad")); ok {
		t.Error("no report, taken")
	}
	now = now.Add(61 * time.Second)
	if line, _ := r.Take(body); line != "img-src stopped inline (and 2 more before it, not said: more than 2 in 60 seconds)" {
		t.Errorf("after the wait: %q", line)
	}
	if len(r.Recent()) != 3 {
		t.Errorf("recent: %v", r.Recent())
	}
}

func TestABoundedServerHoldsNoSenderThatSendsNothing(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		raw, err := io.ReadAll(r.Body)
		if err != nil {
			w.WriteHeader(408)
			return
		}
		fmt.Fprint(w, len(raw))
	})}
	Bound(srv)
	if srv.ReadHeaderTimeout != Patience || srv.IdleTimeout != Patience || srv.MaxHeaderBytes != 64<<10 {
		t.Errorf("Bound: %v %v %d", srv.ReadHeaderTimeout, srv.IdleTimeout, srv.MaxHeaderBytes)
	}
	srv.ReadHeaderTimeout, srv.IdleTimeout = time.Second, time.Second // (the test's own patience)
	go srv.Serve(Capped(l, 3))
	defer srv.Close()
	dial := func() net.Conn {
		c, err := net.Dial("tcp", l.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		return c
	}
	ended := func(c net.Conn, within time.Duration) bool { // (closed by the server, or answered and closed)
		c.SetReadDeadline(time.Now().Add(within))
		_, err := io.Copy(io.Discard, c)
		return err == nil
	}
	c := dial()
	if !ended(c, 3*time.Second) {
		t.Error("a connection that sends nothing was held")
	}
	c = dial()
	fmt.Fprint(c, "GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ")
	if !ended(c, 3*time.Second) {
		t.Error("a head that never ends was held")
	}
	c = dial()
	fmt.Fprint(c, "POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: 5\r\n\r\nhello")
	if got, _ := io.ReadAll(c); !strings.HasSuffix(string(got), "\r\n\r\n5") {
		t.Errorf("a whole request: %q", got)
	}
	held := []net.Conn{dial(), dial(), dial(), dial(), dial()}
	time.Sleep(200 * time.Millisecond)
	open := 0
	for _, c := range held {
		c.SetReadDeadline(time.Now().Add(100 * time.Millisecond))
		if _, err := c.Read(make([]byte, 1)); err != nil && !errors.Is(err, io.EOF) && !strings.Contains(err.Error(), "reset") {
			open++ // (still waited for: its read timed out here)
		}
		defer c.Close()
	}
	if open > 3 {
		t.Errorf("%d connections held at once, past the 3 it's capped at", open)
	}
}

func TestABodyThatStopsArrivingIsCutOff(t *testing.T) {
	b := &timedBody{ReadCloser: io.NopCloser(strings.NewReader("abc")), rc: http.NewResponseController(nil), until: time.Now().Add(-time.Second)}
	if _, err := b.Read(make([]byte, 8)); err == nil {
		t.Error("a body past its time was read on")
	}
}

// A body nobody reads, that stops arriving: net/http reads what's left of it before the answer, with no patience of
// its own, so the answer would wait on the sender for as long as the sender liked.
func TestAnUnreadBodyThatStopsArrivingHoldsNoAnswer(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	old := bodyPatience
	bodyPatience = time.Second
	defer func() { bodyPatience = old }()
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(404) })}
	Bound(srv)
	go srv.Serve(l)
	defer srv.Close()
	c, err := net.Dial("tcp", l.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer c.Close()
	fmt.Fprint(c, "POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\n{\"a\":")
	c.SetReadDeadline(time.Now().Add(5 * time.Second))
	raw, err := io.ReadAll(c)
	if err != nil {
		t.Fatalf("the connection was still held after 5 seconds: %v", err)
	}
	if !strings.Contains(string(raw), "404") {
		t.Errorf("the answer: %q", raw)
	}
	// (and a whole body nobody read: answered, the connection kept)
	c2, err := net.Dial("tcp", l.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	defer c2.Close()
	fmt.Fprint(c2, "POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\nabc")
	c2.SetReadDeadline(time.Now().Add(3 * time.Second))
	got := make([]byte, 64)
	n, _ := c2.Read(got)
	if !strings.Contains(string(got[:n]), "404") || strings.Contains(string(got[:n]), "close") {
		t.Errorf("a whole body: %q", got[:n])
	}
}

func TestHTTPSOfTheAppsOwnIsACertificateForTheLocalNetworkOnly(t *testing.T) {
	// Made once (a second ask makes nothing), its keys the owner's to read only; made again when the names change, by the
	// same authority while the name is one it may sign, by a new one where it isn't; an address that isn't local is left out.
	folder := filepath.Join(t.TempDir(), "https")
	first, err := Certificate(folder, []string{"NAS.local.", "192.168.1.10", "8.8.8.8", "not a name", "[fd00::5]"}, "Tested")
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(first.New, ",") != "authority,certificate" || strings.Join(first.Left, ",") != "8.8.8.8" ||
		strings.Join(first.Names, ",") != "localhost,nas.local,127.0.0.1,192.168.1.10,::1,fd00::5" {
		t.Fatalf("made %v, left %v, for %v", first.New, first.Left, first.Names)
	}
	for _, name := range []string{"server.key", "authority.key"} {
		if info, err := os.Stat(filepath.Join(folder, name)); err != nil || info.Mode().Perm() != 0o600 {
			t.Errorf("%s: %v, where only its owner reads a key", name, info.Mode().Perm())
		}
	}
	authority, _ := os.ReadFile(first.Authority)
	if strings.Contains(string(authority), "PRIVATE KEY") {
		t.Error("the authority's file holds a key, where it's what's handed out")
	}
	ca := readCert(first.Authority)
	if !ca.IsCA || !ca.MaxPathLenZero || !ca.PermittedDNSDomainsCritical || len(ca.PermittedIPRanges) != len(LocalNets) ||
		strings.Join(ca.PermittedDNSDomains, ",") != "home,home.arpa,internal,lan,local,localdomain,localhost,nas.local" {
		t.Errorf("the authority signs for %v and %v", ca.PermittedDNSDomains, ca.PermittedIPRanges)
	}
	again, _ := Certificate(folder, []string{"nas.local", "192.168.1.10", "fd00::5"}, "Tested")
	if len(again.New) != 0 {
		t.Errorf("made %v again, where all of it still held", again.New)
	}
	moved, _ := Certificate(folder, []string{"nas.local", "192.168.1.11"}, "Tested")
	same, _ := os.ReadFile(first.Authority)
	if strings.Join(moved.New, ",") != "certificate" || string(same) != string(authority) {
		t.Errorf("a new address made %v, where the same authority signs for it", moved.New)
	}
	wider, _ := Certificate(folder, []string{"nas.example.com"}, "Tested")
	if strings.Join(wider.New, ",") != "authority,certificate" {
		t.Errorf("a name the authority may not sign made %v", wider.New)
	}
}

func TestANewAuthorityMaySignUnderTheNetworksOwnDomain(t *testing.T) {
	// A new authority may sign under the network's own domains (one word each), so a name under one learnt later is
	// signed by the same authority; a suffix of more than one word is left out; and an authority already made isn't
	// made again for a suffix alone.
	folder := t.TempDir()
	first, err := Certificate(folder, []string{"192.168.1.10"}, "Tested", "Starlit.", "example.com", "-bad")
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(first.Names, ",") != "localhost,127.0.0.1,192.168.1.10,::1" {
		t.Errorf("names %v", first.Names)
	}
	authority := readCert(first.Authority)
	if strings.Join(authority.PermittedDNSDomains, ",") != "home,home.arpa,internal,lan,local,localdomain,localhost,starlit" {
		t.Errorf("permitted %v", authority.PermittedDNSDomains)
	}
	later, _ := Certificate(folder, []string{"192.168.1.10", "nas.starlit"}, "Tested", "starlit")
	if strings.Join(later.New, ",") != "certificate" {
		t.Errorf("a name under the network's domain made %v", later.New)
	}
	other := t.TempDir()
	_, _ = Certificate(other, []string{"192.168.1.10"}, "Tested")
	kept, _ := Certificate(other, []string{"192.168.1.10"}, "Tested", "starlit")
	if len(kept.New) != 0 {
		t.Errorf("a suffix alone made %v", kept.New)
	}
}

func TestAnHTTPSServerMayHandPlainHTTPToItsHandler(t *testing.T) {
	// SecuredOrPlain: a plain HTTP request on the HTTPS port is answered by the handler, told it isn't HTTPS; HTTPS is
	// answered as before on the same port; a connection that sends nothing is closed when the patience runs out.
	made, err := Certificate(t.TempDir(), []string{"nas.local"}, "Tested")
	if err != nil {
		t.Fatal(err)
	}
	raw, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	both, err := SecuredOrPlain(raw, made.Cert, made.Key)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		Set(w.Header(), Options{HTTPS: HTTPS(r, false)})
		if HTTPS(r, false) {
			io.WriteString(w, "https")
		} else {
			io.WriteString(w, "plain")
		}
	})}
	Bound(srv)
	go srv.Serve(both)
	defer srv.Close()
	port := strconv.Itoa(raw.Addr().(*net.TCPAddr).Port)
	resp, err := (&http.Client{Timeout: 5 * time.Second}).Get("http://127.0.0.1:" + port + "/")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if string(body) != "plain" {
		t.Errorf("plain HTTP answered %q", body)
	}
	pool := x509.NewCertPool()
	src, _ := os.ReadFile(made.Authority)
	pool.AppendCertsFromPEM(src)
	resp, err = (&http.Client{Timeout: 5 * time.Second, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: pool}}}).Get("https://localhost:" + port + "/")
	if err != nil {
		t.Fatal(err)
	}
	body, _ = io.ReadAll(resp.Body)
	resp.Body.Close()
	if string(body) != "https" {
		t.Errorf("HTTPS answered %q", body)
	}
}

func TestAnHTTPSServerSendsPlainHTTPOn(t *testing.T) {
	// A browser that trusts the authority is answered at each name the certificate is for, and the handler is told it's
	// HTTPS; one that doesn't isn't; a plain HTTP request on the same port is sent on to https:// at the same host and
	// path, never to another host; and a certificate made anew is served without a restart.
	folder := t.TempDir()
	made, err := Certificate(folder, []string{"nas.local"}, "Tested")
	if err != nil {
		t.Fatal(err)
	}
	plain, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	secured, err := Secured(plain, made.Cert, made.Key)
	if err != nil {
		t.Fatal(err)
	}
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		secure := HTTPS(r, false)
		Set(w.Header(), Options{HTTPS: secure})
		io.WriteString(w, Cookie("session", "abc", 60, secure))
	})}
	Bound(srv)
	go srv.Serve(secured)
	defer srv.Close()
	port := strconv.Itoa(plain.Addr().(*net.TCPAddr).Port)
	trust := func() *http.Client {
		pool := x509.NewCertPool()
		src, _ := os.ReadFile(made.Authority)
		pool.AppendCertsFromPEM(src)
		return &http.Client{Timeout: 5 * time.Second, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: pool}}}
	}
	for _, host := range []string{"localhost", "127.0.0.1"} {
		resp, err := trust().Get("https://" + host + ":" + port + "/")
		if err != nil {
			t.Fatalf("%s: %v", host, err)
		}
		body, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		if string(body) != "__Host-session=abc; Path=/; Max-Age=60; HttpOnly; SameSite=Strict; Secure" || resp.Header.Get(Endpoints) != `csp="/csp-report"` ||
			!strings.HasSuffix(resp.Header.Get("Content-Security-Policy"), "; report-uri /csp-report; report-to csp; sandbox") || resp.Header.Get("Strict-Transport-Security") != "" {
			t.Errorf("%s: %s, %v", host, body, resp.Header)
		}
	}
	if _, err := (&http.Client{Timeout: 5 * time.Second, Transport: &http.Transport{}}).Get("https://localhost:" + port + "/"); err == nil {
		t.Error("answered a browser that wasn't given the authority")
	}
	ask := func(send string) string {
		c, err := net.Dial("tcp", "127.0.0.1:"+port)
		if err != nil {
			t.Fatal(err)
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(5 * time.Second))
		io.WriteString(c, send)
		got, _ := io.ReadAll(c)
		return string(got)
	}
	if got := ask("GET /settings?tab=2 HTTP/1.1\r\nHost: nas.local:" + port + "\r\n\r\n"); !strings.HasPrefix(got, "HTTP/1.1 308 ") ||
		!strings.Contains(got, "\r\nLocation: https://nas.local:"+port+"/settings?tab=2\r\n") {
		t.Errorf("a plain request: %q", got)
	}
	for _, elsewhere := range []string{"GET //other.example/ HTTP/1.1\r\nHost: nas.local\r\n\r\n", "GET https://other.example/ HTTP/1.1\r\nHost: nas.local\r\n\r\n",
		"GET / HTTP/1.0\r\n\r\n"} {
		if got := ask(elsewhere); !strings.HasPrefix(got, "HTTP/1.1 400 ") || strings.Contains(got, "Location") {
			t.Errorf("%q: %q", elsewhere, got)
		}
	}
	before := readCert(made.Cert).SerialNumber
	if _, err := Certificate(folder, []string{"nas.local", "192.168.1.11"}, "Tested"); err != nil {
		t.Fatal(err)
	}
	conn, err := tls.Dial("tcp", "127.0.0.1:"+port, trust().Transport.(*http.Transport).TLSClientConfig)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if conn.ConnectionState().PeerCertificates[0].SerialNumber.Cmp(before) == 0 {
		t.Error("the old certificate still served, after a new one was made")
	}
}

func TestHTTPSIsTheConnectionsOwnOrATrustedProxysWord(t *testing.T) {
	r, _ := http.NewRequest("GET", "/", nil)
	r.Header.Set("X-Forwarded-Proto", "HTTPS , http")
	if !HTTPS(r, true) || HTTPS(r, false) {
		t.Error("a proxy's word is taken from a trusted proxy only")
	}
	r.Header.Set("X-Forwarded-Proto", "http")
	if HTTPS(r, true) {
		t.Error("http, said HTTPS")
	}
	if Cookie("s", "v", 0, false) != "s=v; Path=/; Max-Age=0; HttpOnly; SameSite=Strict" || CookieName("s", true) != "__Host-s" {
		t.Error(Cookie("s", "v", 0, false))
	}
	for _, bad := range [][2]string{{"s", "v; Domain=other.example"}, {"s\r\nX", "v"}, {"", "v"}} {
		func() {
			defer func() {
				if recover() == nil {
					t.Errorf("%q=%q: made a cookie", bad[0], bad[1])
				}
			}()
			Cookie(bad[0], bad[1], 60, true)
		}()
	}
}

func TestWhatIsntSentIsTheCasesList(t *testing.T) {
	want := read(t).NotSent
	if len(NotSent) != len(want) {
		t.Fatalf("NotSent has %d, the cases' list %d", len(NotSent), len(want))
	}
	for i, r := range NotSent {
		c := want[i]
		part := ""
		if c[1] != nil {
			part = *c[1]
		}
		if c[0] == nil || c[2] == nil || c[3] == nil || r != (Retired{*c[0], part, *c[2], *c[3]}) {
			t.Errorf("NotSent[%d] is %v, not the cases' entry", i, r)
		}
	}
	for _, https := range []bool{false, true} {
		for _, page := range []bool{false, true} {
			h := http.Header{}
			for _, kv := range Headers(Options{Page: page, HTTPS: https}) {
				h.Add(kv[0], kv[1])
			}
			if found := RetiredSent(h, https); len(found) != 0 {
				t.Errorf("what's built (page %v, https %v) sends what isn't sent: %v", page, https, found)
			}
		}
	}
}

// A handler that streams, behind Bound: its Flush reaches the writer underneath (the body drained first), and
// http.ResponseController finds that writer through Unwrap for what the held writer doesn't do itself.
func TestAStreamedAnswerFlushesThroughTheHeldWriter(t *testing.T) {
	srv := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		rc := http.NewResponseController(w)
		if err := rc.SetWriteDeadline(time.Now().Add(time.Minute)); !errors.Is(err, http.ErrNotSupported) {
			t.Errorf("the writer underneath wasn't reached: %v", err)
		}
		fmt.Fprint(w, "part")
		if err := rc.Flush(); err != nil {
			t.Errorf("flush: %v", err)
		}
	})}
	Bound(srv)
	w := httptest.NewRecorder()
	srv.Handler.ServeHTTP(w, httptest.NewRequest("POST", "/stream", strings.NewReader("unread")))
	if !w.Flushed || w.Body.String() != "part" {
		t.Errorf("flushed %v, sent %q", w.Flushed, w.Body.String())
	}
}
