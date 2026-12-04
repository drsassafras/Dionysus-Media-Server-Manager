// Package safewrites holds a request that only reads to changing nothing (a shared library from MyStandards: safewrites;
// safewrites.py is its twin, and says why in full). HTTP says a GET, HEAD, OPTIONS or TRACE is safe: a browser sends one
// for any link or picture another site shows, and what guards a server against another site's requests lets them
// through for that. So a read that writes is a hole. The server says which request it's answering (Middleware: the
// request's context carries it), and a writer asked while that's a read is a breach.
//
//	Middleware(next)            around the server's handler: each request said, to its context and of its goroutine
//	Guard(what, detail)         a write about to be made, said: a breach while this goroutine answers a read
//	GuardProcess(detail)        the same of a process about to be started
//	Allowed(kind, why, fn)      fn run as something a read may do, with why: a write as "log", "cache" or "scratch"
//	                            (files, never a process), a command that only reads as "read" (a process, never a
//	                            file); one inside another lets both
//	Check(ctx, what, detail)    Guard, for code that's handed the request's context (a goroutine of its own too)
//	Do(ctx, name, fn)           a declared writer: fn run, but refused (strict) where a read reached it
//	Allow(ctx, kind, why)       a context a read may write under, for Check and Do
//	Breaches()                  what's been found since the server started (tests)
//
// Go has no way to see every write as it's made (Python's audit hook), so a write is held where it's said: the few
// functions every write goes through (the project's own file helpers) ask Guard first, which knows the request by
// the goroutine answering it — no context to hand down. A breach is kept (SAFEWRITES_LOG: a file it's appended to, a
// line of JSON each) and logged; with SAFEWRITES_STRICT=1 it's refused too (ErrWriteDuringRead). What has no request
// (the server starting, a job of its own) writes as it likes; a goroutine started for a read doesn't carry the request
// with it, unless it's given the request's context and asks Check.
//
// Both libraries are held to cases.json. A copy of the template, kept in step with it: never edit it here.
package safewrites

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
)

// Version is the library's.
const Version = 1

// Reads is HTTP's safe methods (RFC 9110, 9.2.1).
var Reads = []string{"GET", "HEAD", "OPTIONS", "TRACE"}

// Kinds is what a read may write, each where it's allowed, with why.
var Kinds = []string{"log", "cache", "scratch", "read"}

// Reason is how many letters a reason has at least.
const Reason = 12

// ErrWriteDuringRead says something was written while a request that only reads was answered (strict: refused).
var ErrWriteDuringRead = errors.New("written while only reading")

// Breach is one thing found; Allowed and Why are set instead of Write where a read was let write a file (Path).
type Breach struct {
	Method  string `json:"method,omitempty"`
	Path    string `json:"path,omitempty"`
	Write   string `json:"write,omitempty"`
	Detail  string `json:"detail,omitempty"`
	Allowed string `json:"allowed,omitempty"`
	Why     string `json:"why,omitempty"`
}

type requestKey struct{}
type allowedKey struct{}
type said struct{ method, path string }
type let struct{ kind, why string }

var (
	mu    sync.Mutex
	found []Breach
	// (the requests being answered, by the goroutine answering each; and how many of them only read: none, and Guard
	// has nothing to look up)
	answering sync.Map
	readsNow  atomic.Int64
)

type state struct {
	now  said
	lets []let
}

// goid is the running goroutine's number, read where the runtime writes it (the first line of its stack: "goroutine
// 12 [running]:"); 0 where it can't be read, which is no request.
func goid() uint64 {
	var buf [64]byte
	s := string(buf[:runtime.Stack(buf[:], false)])
	s = strings.TrimPrefix(s, "goroutine ")
	if i := strings.IndexByte(s, ' '); i > 0 {
		n, _ := strconv.ParseUint(s[:i], 10, 64)
		return n
	}
	return 0
}

func has(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}

// Strict says whether a breach is refused (SAFEWRITES_STRICT=1), not only said.
func Strict() bool { return os.Getenv("SAFEWRITES_STRICT") == "1" }

// With is ctx saying which request is answered.
func With(ctx context.Context, method, path string) context.Context {
	if i := strings.IndexByte(path, '?'); i >= 0 {
		path = path[:i]
	}
	return context.WithValue(ctx, requestKey{}, said{strings.ToUpper(method), path})
}

// Middleware is next with each request said: its context says its method and path (Check), and so does the goroutine
// answering it (Guard), for as long as it's answered.
func Middleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		ctx := With(r.Context(), r.Method, r.URL.Path)
		id, now := goid(), ctx.Value(requestKey{}).(said)
		if id != 0 {
			answering.Store(id, &state{now: now})
			if has(Reads, now.method) {
				readsNow.Add(1)
				defer readsNow.Add(-1)
			}
			defer answering.Delete(id)
		}
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

// Guard says a write about to be made by this goroutine: a breach while it answers a read (but under Allowed). Its
// error is ErrWriteDuringRead where the write is refused (strict), nil otherwise.
func Guard(what, detail string) error {
	if readsNow.Load() == 0 {
		return nil
	}
	got, ok := answering.Load(goid())
	if !ok {
		return nil
	}
	st := got.(*state)
	return check(st.now, st.lets, what, detail, false)
}

// GuardProcess says a process about to be started by this goroutine (detail: its command): a breach while it answers a
// read, but under Allowed as "read".
func GuardProcess(detail string) error {
	if readsNow.Load() == 0 {
		return nil
	}
	got, ok := answering.Load(goid())
	if !ok {
		return nil
	}
	st := got.(*state)
	return check(st.now, st.lets, "a process started", detail, true)
}

// Allowed runs fn as something a read may write, of a kind (Kinds), with why: what this goroutine writes the while is
// let. An error for a kind there isn't, or no reason, with fn not run.
func Allowed(kind, why string, fn func() error) error {
	if _, err := Allow(context.Background(), kind, why); err != nil {
		return err
	}
	if got, ok := answering.Load(goid()); ok {
		st := got.(*state)
		was := st.lets
		st.lets = append(append([]let(nil), was...), let{kind, strings.TrimSpace(why)})
		defer func() { st.lets = was }()
	}
	return fn()
}

// Reading says whether ctx is a request's that only reads.
func Reading(ctx context.Context) bool {
	now, ok := ctx.Value(requestKey{}).(said)
	return ok && has(Reads, now.method)
}

// Allow is ctx letting a read write, of a kind (Kinds), with why; an error for a kind there isn't, or no reason.
func Allow(ctx context.Context, kind, why string) (context.Context, error) {
	if !has(Kinds, kind) {
		return ctx, fmt.Errorf("Allow(%q, …): not a kind of write a read may make (%s)", kind, strings.Join(Kinds, ", "))
	}
	if len(strings.TrimSpace(why)) < Reason {
		return ctx, fmt.Errorf("Allow(%q, …): no reason: say why a read may write this", kind)
	}
	had, _ := ctx.Value(allowedKey{}).([]let)
	return context.WithValue(ctx, allowedKey{}, append(append([]let(nil), had...), let{kind, strings.TrimSpace(why)})), nil
}

// MustAllow is Allow for a kind and reason written in the code: a panic where they aren't ones.
func MustAllow(ctx context.Context, kind, why string) context.Context {
	out, err := Allow(ctx, kind, why)
	if err != nil {
		panic(err)
	}
	return out
}

func keep(b Breach) {
	where := os.Getenv("SAFEWRITES_LOG")
	if where == "" {
		return
	}
	line, err := json.Marshal(b)
	if err != nil {
		return
	}
	mu.Lock()
	defer mu.Unlock()
	// #nosec G703 -- (SAFEWRITES_LOG: where whoever runs the server says its log goes, never a request's word)
	fh, err := os.OpenFile(where, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return
	}
	defer fh.Close()
	_, _ = fh.Write(append(line, '\n'))
}

func cut(s string) string {
	if len(s) > 300 {
		return s[:300]
	}
	return s
}

// Check says a write about to be made, for code handed the request's context: a breach while a read is answered (but
// where it's allowed). Its error is ErrWriteDuringRead where the write is refused (strict), nil otherwise: the write
// goes on, said.
func Check(ctx context.Context, what, detail string) error {
	now, ok := ctx.Value(requestKey{}).(said)
	if !ok {
		return nil
	}
	lets, _ := ctx.Value(allowedKey{}).([]let)
	return check(now, lets, what, detail, false)
}

// CheckProcess is Check of a process about to be started (detail: its command): let under "read".
func CheckProcess(ctx context.Context, detail string) error {
	now, ok := ctx.Value(requestKey{}).(said)
	if !ok {
		return nil
	}
	lets, _ := ctx.Value(allowedKey{}).([]let)
	return check(now, lets, "a process started", detail, true)
}

func check(now said, lets []let, what, detail string, process bool) error {
	if !has(Reads, now.method) {
		return nil
	}
	for i := len(lets) - 1; i >= 0; i-- { // (a write under "log", "cache" or "scratch"; a process under "read")
		if (lets[i].kind == "read") != process {
			continue
		}
		if detail != "" && !process {
			keep(Breach{Allowed: lets[i].kind, Why: lets[i].why, Path: cut(detail)})
		}
		return nil
	}
	b := Breach{Method: now.method, Path: now.path, Write: what, Detail: cut(detail)}
	mu.Lock()
	found = append(found, b)
	mu.Unlock()
	keep(b)
	where := now.path
	if where == "" {
		where = "(a request)"
	}
	msg := fmt.Sprintf("%s %s wrote while only reading: %s", now.method, where, what)
	if detail != "" {
		msg += " (" + cut(detail) + ")"
	}
	if Strict() {
		return fmt.Errorf("%w: %s", ErrWriteDuringRead, msg)
	}
	log.Print("safewrites: " + msg)
	return nil
}

// Do runs fn as the declared writer name: refused (strict) where a read reached it.
func Do(ctx context.Context, name string, fn func() error) error {
	if err := Check(ctx, "writer "+name, ""); err != nil {
		return err
	}
	return fn()
}

// Breaches is what's been found since the process started.
func Breaches() []Breach {
	mu.Lock()
	defer mu.Unlock()
	return append([]Breach(nil), found...)
}

// Forget forgets what's been found (tests).
func Forget() {
	mu.Lock()
	found = nil
	mu.Unlock()
}
