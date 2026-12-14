// Package routes is a shared library from MyStandards (routes): everything that can be asked of a server is declared,
// and one front door holds every request to it before any of the app's code runs. The table says each route (its
// method and path), each input it takes (in its query, in its body) with a kind and a limit, and what a route that
// isn't a read changes. What isn't declared is refused: a route that isn't there (404), a field that isn't named, a
// value of the wrong kind or past its limit (400), a body too big (413). The refusal says which field and which rule,
// never the value.
//
//	table, err := routes.Load(tableJSON)                  the table, as the app ships it (go:embed)
//	http.ListenAndServe(addr, table.Middleware(mux, routes.Options{}))
//	asked := routes.From(r)                               what was asked, checked: Query, Body, Rest, Entry
//
// The table, its kinds and its rules are routes.py's, word for word (see there); both are held to cases.json.
// Options.Report only says what it would refuse (ROUTES_LOG, the log) and lets the request on, for a server whose
// table is still being written; ROUTES_REFUSE=1 refuses whatever the code says (tests). Options.Refused answers a
// refusal the app's own way (its own headers). The door also holds how often each client asks each route (the
// table's "limit", else Burst at once and PerSecond more each second after): past it, 429 with Retry-After. A copy of
// the template, kept in step with it: never edit it here.
package routes

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

// Version is the library's.
const Version = 2

// MaxBody is a body's most bytes unless its route says "max"; MaxList a list's most values.
const (
	MaxBody = 1 << 20
	MaxList = 1000
)

// Burst and PerSecond are how often one client may ask one route, unless the table's "limit" says: this many at once,
// this many more each second after. Clients is how many client and route pairs are counted at once.
const (
	Burst     = 300
	PerSecond = 30
	Clients   = 10000
)

var reads = map[string]bool{"GET": true, "HEAD": true, "OPTIONS": true, "TRACE": true}
var keys = []string{"query", "body", "changes", "serves", "rest", "max", "note"}

// Refused is a request the table doesn't allow: the status to answer with, and why in words (never the value sent).
type Refused struct {
	Status int
	Why    string
	Wait   time.Duration // (a 429's: how long till it may be asked again)
}

func (e *Refused) Error() string { return e.Why }

func refuse(status int, why string) *Refused { return &Refused{Status: status, Why: why} }

type bucket struct {
	left float64
	at   time.Time
}

// limit is how often one client may ask one route (a token bucket): burst at once, perSecond more each second after.
type limit struct {
	burst, perSecond float64
	clock            func() time.Time
	mu               sync.Mutex
	held             map[[2]string]bucket
}

func (l *limit) wait(client, route string) time.Duration {
	now, key := l.clock(), [2]string{client, route}
	l.mu.Lock()
	defer l.mu.Unlock()
	b, ok := l.held[key]
	if !ok {
		b = bucket{l.burst, now}
	}
	if gone := now.Sub(b.at).Seconds(); gone > 0 {
		b.left = math.Min(l.burst, b.left+gone*l.perSecond)
	}
	b.at = now
	if b.left < 1 {
		l.held[key] = b
		return time.Duration((1 - b.left) / l.perSecond * float64(time.Second))
	}
	if !ok && len(l.held) >= Clients { // (the longest quiet half let go: they're the fullest)
		keys := make([][2]string, 0, len(l.held))
		for k := range l.held {
			keys = append(keys, k)
		}
		sort.Slice(keys, func(i, j int) bool { return l.held[keys[i]].at.Before(l.held[keys[j]].at) })
		for _, k := range keys[:Clients/2] {
			delete(l.held, k)
		}
	}
	b.left--
	l.held[key] = b
	return 0
}

// Kind is a kind as the table says it, read.
type Kind struct {
	Name   string // text, int, number, bool, id, path, url, object, json, "one of", "list of"
	N      int    // text: its most characters
	Lo, Hi int64  // int, number: its range
	Words  []string
	Of     *Kind // list of: what of
}

var (
	idRE    = regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`)
	intRE   = regexp.MustCompile(`^-?\d{1,18}$`)
	numRE   = regexp.MustCompile(`^-?\d{1,18}(\.\d{1,18})?$`)
	wholeRE = regexp.MustCompile(`^-?\d+$`)
	kindRE  = regexp.MustCompile(`^(?:(text) (\d+)|(int|number) (-?\d+)\.\.(-?\d+)|(bool|id|path|url|object|json)|(one of) (\S(?:.*\S)?)|(list of) (.+))$`)
	urlRE   = regexp.MustCompile(`(?i)^https?://[^\s/?#]+`)
	ctlRE   = regexp.MustCompile(`[\s\x00-\x1f]`)
	keyRE   = regexp.MustCompile(`^([A-Z]+) (/\S*)$`)
	escRE   = regexp.MustCompile(`%([^0-9A-Fa-f]|$|.[^0-9A-Fa-f]|.$)`)
)

// ParseKind reads a kind; an error where it's none of them.
func ParseKind(said string) (*Kind, error) {
	m := kindRE.FindStringSubmatch(strings.TrimSpace(said))
	if m == nil {
		return nil, fmt.Errorf("%q isn't a kind (text N, int LO..HI, number LO..HI, bool, one of a|b|c, id, path, url, list of KIND, object, json)", said)
	}
	switch {
	case m[1] != "":
		n, err := strconv.Atoi(m[2])
		if err != nil {
			return nil, fmt.Errorf("%q: its most is too big", said)
		}
		return &Kind{Name: "text", N: n}, nil
	case m[3] != "":
		lo, err1 := strconv.ParseInt(m[4], 10, 64)
		hi, err2 := strconv.ParseInt(m[5], 10, 64)
		if err1 != nil || err2 != nil || lo > hi {
			return nil, fmt.Errorf("%q: its range is the wrong way round", said)
		}
		return &Kind{Name: m[3], Lo: lo, Hi: hi}, nil
	case m[6] != "":
		return &Kind{Name: m[6]}, nil
	case m[7] != "":
		words := strings.Split(m[8], "|")
		for i, w := range words {
			words[i] = strings.TrimSpace(w)
			if words[i] == "" {
				return nil, fmt.Errorf("%q: an empty word", said)
			}
		}
		return &Kind{Name: "one of", Words: words}, nil
	}
	of, err := ParseKind(m[10])
	if err != nil {
		return nil, err
	}
	if of.Name == "list of" || of.Name == "object" || of.Name == "json" {
		return nil, fmt.Errorf("%q: a list of lists, or of objects, is an object", said)
	}
	return &Kind{Name: "list of", Of: of}, nil
}

func (k *Kind) String() string {
	switch k.Name {
	case "text":
		return fmt.Sprintf("text %d", k.N)
	case "int", "number":
		return fmt.Sprintf("%s %d..%d", k.Name, k.Lo, k.Hi)
	case "one of":
		return "one of " + strings.Join(k.Words, "|")
	case "list of":
		return "list of " + k.Of.String()
	}
	return k.Name
}

// fits says whether a value is of a kind: the value as the handler gets it, or the rule it broke. typed: a JSON
// value (a number is a number); else a word from a query (everything is text, read as its kind).
func (k *Kind) fits(v any, typed bool) (any, string) {
	switch k.Name {
	case "list of":
		list, ok := v.([]any)
		if !ok {
			return nil, "isn't a list"
		}
		if len(list) > MaxList {
			return nil, fmt.Sprintf("has more than %d", MaxList)
		}
		out := make([]any, 0, len(list))
		for _, x := range list {
			got, why := k.Of.fits(x, typed)
			if why != "" {
				return nil, "has one that " + why
			}
			out = append(out, got)
		}
		return out, ""
	case "json":
		if typed {
			return v, ""
		}
		return nil, "isn't JSON"
	case "object":
		switch v.(type) {
		case map[string]any, []any:
			if typed {
				return v, ""
			}
		}
		return nil, "isn't an object"
	case "bool":
		if typed {
			if b, ok := v.(bool); ok {
				return b, ""
			}
			return nil, "isn't true or false"
		}
		switch v {
		case "1", "true":
			return true, ""
		case "0", "false":
			return false, ""
		}
		return nil, "isn't true or false"
	case "int", "number":
		not := "isn't a number"
		if k.Name == "int" {
			not = "isn't a whole number"
		}
		var s string
		if typed {
			n, ok := v.(json.Number)
			if !ok {
				return nil, not
			}
			s = string(n)
			if k.Name == "int" && !wholeRE.MatchString(s) {
				return nil, not
			}
		} else {
			w, ok := v.(string)
			if !ok || (k.Name == "int" && !intRE.MatchString(w)) || (k.Name == "number" && !numRE.MatchString(w)) {
				return nil, not
			}
			s = w
		}
		outside := fmt.Sprintf("isn't from %d to %d", k.Lo, k.Hi)
		if wholeRE.MatchString(s) {
			n, err := strconv.ParseInt(s, 10, 64)
			if err != nil {
				return nil, outside // (a whole number too big to hold is past any range)
			}
			if n < k.Lo || n > k.Hi {
				return nil, outside
			}
			return n, ""
		}
		f, err := strconv.ParseFloat(s, 64)
		if err != nil || math.IsInf(f, 0) || math.IsNaN(f) {
			return nil, not
		}
		if f < float64(k.Lo) || f > float64(k.Hi) {
			return nil, outside
		}
		return f, ""
	}
	s, ok := v.(string)
	if !ok {
		return nil, "isn't text"
	}
	if strings.ContainsRune(s, 0) {
		return nil, "has a character no text has"
	}
	switch k.Name {
	case "text":
		if utf8.RuneCountInString(s) > k.N {
			return nil, fmt.Sprintf("is longer than %d", k.N)
		}
	case "one of":
		found := false
		for _, w := range k.Words {
			found = found || w == s
		}
		if !found {
			return nil, "isn't one of its words"
		}
	case "id":
		if !idRE.MatchString(s) {
			return nil, "isn't an id (letters, digits, _ and -, at most 128)"
		}
	case "path":
		bad := utf8.RuneCountInString(s) > 4096
		for _, part := range strings.Split(strings.ReplaceAll(s, `\`, "/"), "/") {
			bad = bad || part == ".."
		}
		if bad {
			return nil, "isn't a path without .. in it"
		}
	case "url":
		if utf8.RuneCountInString(s) > 2048 || !urlRE.MatchString(s) || ctlRE.MatchString(s) {
			return nil, "isn't an http or https address"
		}
	}
	return s, ""
}

type field struct {
	name   string
	kind   *Kind
	needed bool
}

// Entry is a route as declared.
type Entry struct {
	Key, Method, Path string
	Changes, Serves   string
	Max               int64
	Any               bool // its body is bytes the handler reads
	query, body       []field
	hasBody           bool
	rest              *Kind
}

// Asked is what a request asked, checked: Query and Body (each field's value; Body nil where there's none, the bytes
// of an "any" body under Raw), Rest (what a /* path had after it), Entry (its route), Raw (the body as sent).
type Asked struct {
	Entry string
	Query map[string]any
	Body  map[string]any
	Rest  string
	Raw   []byte
}

// Table is the table, read and held to its own rules.
type Table struct {
	exact map[string]*Entry
	under []*Entry
	paths map[string]bool
	limit *limit
	Clock func() time.Time // (what the limit counts time by: time.Now unless set)
}

func fields(key string, said json.RawMessage, body bool) ([]field, error) {
	if len(said) == 0 || string(said) == "null" {
		return nil, nil
	}
	dec := json.NewDecoder(bytes.NewReader(said))
	tok, err := dec.Token()
	if d, ok := tok.(json.Delim); err != nil || !ok || d != '{' {
		where := "query"
		if body {
			where = "body"
		}
		return nil, fmt.Errorf("%s: its %s is {field: kind}", key, where)
	}
	var out []field
	for dec.More() { // (in the order they're written)
		nameTok, err := dec.Token()
		if err != nil {
			return nil, err
		}
		var k string
		if err := dec.Decode(&k); err != nil {
			return nil, fmt.Errorf("%s: %v: a kind is said in words", key, nameTok)
		}
		got, err := ParseKind(k)
		if err != nil {
			return nil, fmt.Errorf("%s: %w", key, err)
		}
		name := nameTok.(string)
		if !body && (got.Name == "object" || got.Name == "json") {
			return nil, fmt.Errorf("%s: %s: a query has no objects", key, name)
		}
		out = append(out, field{strings.TrimRight(name, "!"), got, strings.HasSuffix(name, "!")})
	}
	return out, nil
}

// Load reads the table from its JSON: its "routes" where it has them, else itself.
func Load(said []byte) (*Table, error) {
	var whole map[string]json.RawMessage
	if err := json.Unmarshal(said, &whole); err != nil {
		return nil, errors.New("the table isn't {route: entry}")
	}
	t := &Table{exact: map[string]*Entry{}, paths: map[string]bool{}}
	t.limit = &limit{burst: Burst, perSecond: PerSecond, held: map[[2]string]bucket{}, clock: func() time.Time {
		if t.Clock != nil {
			return t.Clock()
		}
		return time.Now()
	}}
	if inner, ok := whole["routes"]; ok {
		var routes map[string]json.RawMessage
		if json.Unmarshal(inner, &routes) == nil {
			for k := range whole {
				if k != "routes" && k != "limit" {
					return nil, errors.New(`a table says "routes" and "limit", and nothing else`)
				}
			}
			if said, ok := whole["limit"]; ok {
				if err := t.limit.read(said); err != nil {
					return nil, err
				}
			}
			whole = routes
		}
	}
	for key, raw := range whole {
		m := keyRE.FindStringSubmatch(key)
		if m == nil || m[1] == "HEAD" || m[1] == "OPTIONS" || m[1] == "TRACE" {
			return nil, fmt.Errorf("%q: a route is \"<METHOD> /path\" (a HEAD is its GET's; an OPTIONS is any declared path's)", key)
		}
		var said map[string]json.RawMessage
		if err := json.Unmarshal(raw, &said); err != nil || said == nil {
			return nil, fmt.Errorf("%s: an entry says %s, and nothing else", key, strings.Join(keys, ", "))
		}
		for k := range said {
			known := false
			for _, want := range keys {
				known = known || k == want
			}
			if !known {
				return nil, fmt.Errorf("%s: an entry says %s, and nothing else", key, strings.Join(keys, ", "))
			}
		}
		e := &Entry{Key: key, Method: m[1], Path: m[2], Max: MaxBody}
		var err error
		if e.query, err = fields(key, said["query"], false); err != nil {
			return nil, err
		}
		if b := said["body"]; len(b) > 0 && string(b) != "null" {
			if string(b) == `"any"` {
				e.Any = true
			} else if e.body, err = fields(key, b, true); err != nil {
				return nil, err
			} else {
				e.hasBody = true
			}
		}
		if b := said["max"]; len(b) > 0 {
			if err := json.Unmarshal(b, &e.Max); err != nil || e.Max < 0 || !wholeRE.Match(bytes.TrimSpace(b)) {
				return nil, fmt.Errorf("%s: \"max\" is a number of bytes", key)
			}
		}
		rest := "path"
		if b := said["rest"]; len(b) > 0 {
			if err := json.Unmarshal(b, &rest); err != nil {
				return nil, fmt.Errorf("%s: \"rest\" is a kind", key)
			}
		}
		if e.rest, err = ParseKind(rest); err != nil {
			return nil, fmt.Errorf("%s: %w", key, err)
		}
		json.Unmarshal(said["changes"], &e.Changes)
		json.Unmarshal(said["serves"], &e.Serves)
		if reads[e.Method] && (e.hasBody || e.Any) {
			return nil, fmt.Errorf("%s: a read takes no body", key)
		}
		switch {
		case strings.HasSuffix(e.Path, "/*"):
			t.under = append(t.under, e)
		case strings.Contains(e.Path, "*"):
			return nil, fmt.Errorf("%s: a * is only a path's last part (/files/*)", key)
		default:
			t.exact[e.Method+" "+e.Path] = e
		}
		t.paths[e.Path] = true
	}
	sort.SliceStable(t.under, func(i, j int) bool { return len(t.under[i].Path) > len(t.under[j].Path) }) // (the longest first)
	return t, nil
}

func (l *limit) read(said json.RawMessage) error {
	bad := errors.New(`"limit" is {"burst": a whole number, 1 or more, "per_second": a number more than 0}`)
	var got map[string]json.RawMessage
	if json.Unmarshal(said, &got) != nil || got == nil {
		return bad
	}
	for k, raw := range got {
		var n float64
		if json.Unmarshal(raw, &n) != nil {
			return bad
		}
		switch {
		case k == "burst" && n >= 1 && wholeRE.Match(bytes.TrimSpace(raw)):
			l.burst = n
		case k == "per_second" && n > 0:
			l.perSecond = n
		default:
			return bad
		}
	}
	return nil
}

// Wait says how often client asks: 0 where this request may go on (counted against its route, each address under a /*
// route apart — its own file —, and every address that's no route as one), else how long till it may.
func (t *Table) Wait(client, method, target string) time.Duration {
	path, _, _ := strings.Cut(target, "?")
	path, _, _ = strings.Cut(path, "#")
	route := ""
	if p, err := plain(path, false); err == nil {
		if e, rest := t.entry(strings.ToUpper(method), p); e != nil {
			route = e.Key + rest
		}
	}
	return t.limit.wait(client, route)
}

// MustLoad is Load for a table the program can't run without (one it ships: go:embed).
func MustLoad(said []byte) *Table {
	t, err := Load(said)
	if err != nil {
		panic("routes: " + err.Error())
	}
	return t
}

func (t *Table) entry(method, path string) (*Entry, string) {
	if method == "HEAD" {
		method = "GET"
	}
	if e := t.exact[method+" "+path]; e != nil {
		return e, ""
	}
	for _, e := range t.under {
		head := e.Path[:len(e.Path)-1]
		if e.Method == method && strings.HasPrefix(path, head) {
			return e, path[len(head):]
		}
	}
	return nil, ""
}

// Knows says whether a path is some route's, by any method (an OPTIONS of it goes through).
func (t *Table) Knows(path string) bool {
	for p := range t.paths {
		if p == path || (strings.HasSuffix(p, "/*") && strings.HasPrefix(path, p[:len(p)-1])) {
			return true
		}
	}
	return false
}

// Listed is a route for a person to read.
type Listed struct {
	Route   string            `json:"route"`
	Query   map[string]string `json:"query"`
	Body    any               `json:"body"`
	Changes string            `json:"changes"`
	Serves  string            `json:"serves"`
}

// Listing is the table for a person to read, by path.
func (t *Table) Listing() []Listed {
	say := func(fs []field) map[string]string {
		out := map[string]string{}
		for _, f := range fs {
			name := f.name
			if f.needed {
				name += "!"
			}
			out[name] = f.kind.String()
		}
		return out
	}
	every := append([]*Entry{}, t.under...)
	for _, e := range t.exact {
		every = append(every, e)
	}
	sort.Slice(every, func(i, j int) bool {
		if every[i].Path != every[j].Path {
			return every[i].Path < every[j].Path
		}
		return every[i].Method < every[j].Method
	})
	out := make([]Listed, 0, len(every))
	for _, e := range every {
		l := Listed{Route: e.Key, Query: say(e.query), Changes: e.Changes, Serves: e.Serves}
		if e.Any {
			l.Body = "any"
		} else if e.hasBody {
			l.Body = say(e.body)
		}
		out = append(out, l)
	}
	return out
}

func plain(s string, plus bool) (string, error) {
	if escRE.MatchString(s) {
		return "", errors.New("a % that starts no byte")
	}
	var got string
	var err error
	if plus {
		got, err = url.QueryUnescape(s)
	} else {
		got, err = url.PathUnescape(s)
	}
	if err != nil || !utf8.ValidString(got) {
		return "", errors.New("not UTF-8")
	}
	return got, nil
}

func held(fs []field, sent map[string]any, typed bool, where string) (map[string]any, *Refused) {
	known := map[string]bool{}
	for _, f := range fs {
		known[f.name] = true
	}
	for name := range sent {
		if !known[name] {
			return nil, refuse(400, "the "+where+" has a field that isn't declared")
		}
	}
	out := map[string]any{}
	for _, f := range fs {
		v, there := sent[f.name]
		if !there {
			if f.needed {
				return nil, refuse(400, f.name+" (in the "+where+") is missing")
			}
			continue
		}
		if !typed { // (a query: each field's words, one unless it's a list)
			words := v.([]any)
			if f.kind.Name != "list of" {
				if len(words) > 1 {
					return nil, refuse(400, f.name+" (in the "+where+") is said twice")
				}
				v = words[0]
			}
		}
		got, why := f.kind.fits(v, typed)
		if why != "" {
			return nil, refuse(400, f.name+" (in the "+where+") "+why)
		}
		out[f.name] = got
	}
	return out, nil
}

// Ask is the door: a request held to the table. target is its path and query as sent; length its body's bytes as it
// says (-1: it doesn't); read reads that many. The checked request, or why it's refused.
func (t *Table) Ask(method, target string, length int64, contentType string, read func(n int64) []byte) (*Asked, *Refused) {
	method = strings.ToUpper(method)
	path, query, _ := strings.Cut(target, "?")
	path, _, _ = strings.Cut(path, "#")
	path, err := plain(path, false)
	if err != nil {
		return nil, refuse(400, "the path can't be read")
	}
	if method == "OPTIONS" {
		if t.Knows(path) {
			return &Asked{Query: map[string]any{}}, nil
		}
		return nil, refuse(404, "no such route")
	}
	e, rest := t.entry(method, path)
	if e == nil {
		if t.Knows(path) {
			return nil, refuse(405, "the route isn't asked that way")
		}
		return nil, refuse(404, "no such route")
	}
	if rest != "" {
		if _, why := e.rest.fits(rest, false); why != "" {
			return nil, refuse(400, "the path "+why)
		}
	}
	asked := &Asked{Entry: e.Key, Rest: rest}
	seen := map[string]any{}
	parts := 0
	for _, part := range strings.Split(query, "&") {
		if part == "" {
			continue
		}
		if parts++; parts > MaxList {
			return nil, refuse(400, "the query can't be read")
		}
		name, v, _ := strings.Cut(part, "=")
		name, err1 := plain(name, true)
		v, err2 := plain(v, true)
		if err1 != nil || err2 != nil {
			return nil, refuse(400, "the query can't be read")
		}
		had, _ := seen[name].([]any)
		seen[name] = append(had, v)
	}
	var no *Refused
	if asked.Query, no = held(e.query, seen, false, "query"); no != nil {
		return nil, no
	}
	if length < 0 && reads[method] {
		length = 0
	}
	if length < 0 {
		return nil, refuse(411, "the body doesn't say how long it is")
	}
	if length > 0 && !e.hasBody && !e.Any {
		return nil, refuse(400, "the route takes no body")
	}
	if length > e.Max {
		return nil, refuse(413, fmt.Sprintf("the body is more than %d bytes", e.Max))
	}
	if length > 0 && read != nil {
		asked.Raw = read(length)
	}
	if e.hasBody {
		data := map[string]any{}
		if len(bytes.TrimSpace(asked.Raw)) > 0 {
			if contentType != "" && !strings.Contains(strings.ToLower(contentType), "json") {
				return nil, refuse(400, "the body isn't sent as JSON")
			}
			raw := bytes.TrimPrefix(asked.Raw, []byte("\xef\xbb\xbf"))
			dec := json.NewDecoder(bytes.NewReader(raw))
			dec.UseNumber()
			var v any
			if !utf8.Valid(raw) || dec.Decode(&v) != nil || dec.More() {
				return nil, refuse(400, "the body isn't JSON")
			}
			obj, ok := v.(map[string]any)
			if !ok {
				return nil, refuse(400, "the body isn't an object")
			}
			data = obj
		}
		if asked.Body, no = held(e.body, data, true, "body"); no != nil {
			return nil, no
		}
	}
	return asked, nil
}

type askedKey struct{}

// From is what a request asked, checked by the door (an empty one where the door only reported, or there's none).
func From(r *http.Request) *Asked {
	if a, ok := r.Context().Value(askedKey{}).(*Asked); ok {
		return a
	}
	return &Asked{Query: map[string]any{}}
}

// Options are the door's: Report (only say what would be refused, and let it on) and Refused (answer a refusal the
// app's own way, with its own headers).
type Options struct {
	Report  bool
	Refused func(w http.ResponseWriter, r *http.Request, status int, why string)
}

// Refusing says whether what's not declared is refused: unless only reporting, or ROUTES_REFUSE=1 (tests) whatever.
func Refusing(o Options) bool { return !o.Report || os.Getenv("ROUTES_REFUSE") == "1" }

var logLock sync.Mutex

func said(method, target string, no *Refused, refused bool) {
	path, _, _ := strings.Cut(target, "?")
	if len(path) > 300 {
		path = path[:300]
	}
	on := ""
	if !refused {
		on = ", let on: only reporting"
	}
	log.Printf("routes: %s %s: %s (%d%s)", method, path, no.Why, no.Status, on)
	kept := os.Getenv("ROUTES_LOG")
	if kept == "" {
		return
	}
	line, _ := json.Marshal(map[string]any{"method": method, "path": path, "status": no.Status, "why": no.Why, "refused": refused})
	logLock.Lock()
	defer logLock.Unlock()
	// #nosec G703 -- (ROUTES_LOG: where whoever runs the server says its log goes, never a request's word)
	if fh, err := os.OpenFile(kept, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600); err == nil {
		fh.Write(append(line, '\n'))
		fh.Close()
	}
}

const letGo = 8 << 20 // (bytes of a refused request's unread body read and dropped before it's answered)

// Middleware puts a handler behind the door: every request asks the table first. Refused, it's answered here
// (Options.Refused where there is one; else the bare status) and the handler never runs.
func (t *Table) Middleware(next http.Handler, o Options) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		length := r.ContentLength
		if r.Body == nil || r.Body == http.NoBody {
			length = 0
		}
		var short bool
		var taken []byte
		var asked *Asked
		var no *Refused
		client, _, err := net.SplitHostPort(r.RemoteAddr)
		if err != nil {
			client = r.RemoteAddr
		}
		if wait := t.Wait(client, r.Method, r.URL.RequestURI()); wait > 0 {
			no = &Refused{Status: 429, Why: "too many requests: ask again later", Wait: wait}
		} else {
			asked, no = t.Ask(r.Method, r.URL.RequestURI(), length, r.Header.Get("Content-Type"), func(n int64) []byte {
				raw, err := io.ReadAll(io.LimitReader(r.Body, n))
				short = err != nil
				taken = raw
				return raw
			})
		}
		if no == nil && short {
			no = refuse(400, "the body's length can't be read")
		}
		if no != nil {
			said(r.Method, r.URL.RequestURI(), no, Refusing(o))
			if Refusing(o) {
				w.Header().Set("Connection", "close") // (what it sent and wasn't read goes with the connection)
				// (what of its body wasn't read, read and dropped before the answer: closing on bytes still unread resets
				// the connection, and who sent them loses the answer with it. Never kept, never more than letGo, not waited on long)
				if left := length - int64(len(taken)); left > 0 && left <= letGo && r.Body != nil {
					http.NewResponseController(w).SetReadDeadline(time.Now().Add(5 * time.Second))
					io.CopyN(io.Discard, r.Body, left)
				}
				if o.Refused != nil {
					o.Refused(w, r, no.Status, no.Why)
					return
				}
				body, _ := json.Marshal(map[string]string{"error": no.Why})
				if no.Wait > 0 {
					w.Header().Set("Retry-After", strconv.Itoa(int(math.Ceil(no.Wait.Seconds()))))
				}
				w.Header().Set("Content-Type", "application/json")
				w.Header().Set("Cache-Control", "no-store")
				w.Header().Set("X-Content-Type-Options", "nosniff")
				w.WriteHeader(no.Status)
				if r.Method != http.MethodHead {
					w.Write(body)
				}
				return
			}
			asked = &Asked{Query: map[string]any{}}
			if taken != nil { // (only reported: the body the door read is there for the code still, as it was sent)
				r.Body = io.NopCloser(io.MultiReader(bytes.NewReader(taken), r.Body))
			}
		} else if asked.Raw != nil {
			r.Body = io.NopCloser(bytes.NewReader(asked.Raw)) // (the body, still there for the code that reads it itself)
		}
		next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), askedKey{}, asked)))
	})
}
