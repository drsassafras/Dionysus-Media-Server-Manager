// Package secureheaders is what every response of every server of mine sends, built in one place, and the standard
// it's held to, checked in one place (a shared library from MyStandards: secureheaders; secureheaders.py is its twin, and
// says the standard in full). The strictest a browser takes: a Content-Security-Policy that starts from default-src 'none'
// and names only the server's own files, nonces and hashes, with Trusted Types; other sites' windows and files kept apart
// (Cross-Origin-Opener-Policy, -Embedder-Policy, -Resource-Policy); every browser feature off (Permissions-Policy) but the
// ones the app uses; nosniff, never framed, no referrer, never a shared cache.
//
//	Headers(o)      the headers of one response, as name and value pairs (a panic for a value the standard doesn't
//	                take, so a loose one is never sent: Build says it as an error instead)
//	CSP(o)          its Content-Security-Policy alone (o.Page: a page, never sandboxed; anything else is)
//	Integrity(path) a file's integrity hash as it's served ("sha384-…"), for the <script src> that loads it:
//	                every response says Integrity-Policy: blocked-destinations=(script)
//	Bound(srv)      a server made to hold no connection that isn't sending: a request's head and its body each
//	                arrive within Patience (a second more for each Rate bytes of a body), an idle connection is
//	                closed after as long. Capped(listener, Most): no more connections than that at once
//	NewReports(…)   what takes a browser's reports of a rule broken, POSTed to Reports (the policy's report-uri):
//	                Take(body) is the line to log for one, or none (no report, or more than it takes in a while)
//	Certificate(…)  HTTPS of the app's own, off unless it asks: a certificate for the names the server is reached by,
//	                signed by an authority made beside it that signs for the local network and nothing else.
//	                Secured(listener, cert, key) serves with it (TLS 1.2 and up; a plain HTTP request on the same
//	                port is sent on to https://, or with SecuredOrPlain handed to the server to answer). Options.HTTPS: the request came over HTTPS (HTTPS(r, proxied)), so
//	                the Reporting API is told where reports go too. Cookie(…): a Set-Cookie's value, Secure and
//	                named __Host-… over HTTPS. Never sent: Strict-Transport-Security (see secureheaders.py)
//	Problems(h)     what a response's headers get wrong, each with its check: none, held to the standard
//
// Both libraries are held to cases.json. A copy of the template, kept in step with it: never edit it here.
package secureheaders

import (
	"bufio"
	"bytes"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha1" // #nosec G505 -- (a key's identifier in its certificate, as RFC 5280 says it: nothing is kept secret by it)
	"crypto/sha512"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

// Reports is where a browser reports what a page did that its policy stopped: this path of the server's own, on every
// server (a POST of the browser's own making: no token of the page's goes with it). Said by report-uri alone: report-to
// is taken by a browser from an HTTPS page only, and one that's named silences report-uri.
const Reports = "/csp-report"

// Endpoint is the Reporting API's name for the same address (over HTTPS: report-to csp), and Endpoints the header
// that says where that name is (csp="/csp-report").
const (
	Endpoint  = "csp"
	Endpoints = "Reporting-Endpoints"
)

// ReportMax is the most bytes a report's body may be (its route's "max").
const ReportMax = 16 << 10

// Version is the library's.
const Version = 1

// Features is every feature a page could ask the browser for (Permissions-Policy), each off unless the app says it uses
// it: every one on Chromium's own list (document.featurePolicy.features(), Chromium 159) but its client hints (ch-…), and
// web-share. Not the ad features of Chrome's own build, nor interest-cohort: Chromium doesn't know them, and says so on
// every page (see secureheaders.py). Chromium alone reads the header; Firefox and Safari ignore it.
var Features = []string{"accelerometer", "aria-notify", "autoplay", "bluetooth", "camera", "captured-surface-control",
	"clipboard-read", "clipboard-write", "compute-pressure", "cross-origin-isolated", "deferred-fetch", "deferred-fetch-minimal",
	"digital-credentials-create", "digital-credentials-get", "display-capture", "encrypted-media", "focus-without-user-activation",
	"fullscreen", "gamepad", "geolocation", "gyroscope", "hid", "identity-credentials-get", "idle-detection", "keyboard-map",
	"language-detector", "language-model", "local-fonts", "local-network", "local-network-access", "loopback-network",
	"magnetometer", "media-playback-while-not-visible", "microphone", "midi", "on-device-speech-recognition", "otp-credentials",
	"payment", "picture-in-picture", "private-state-token-issuance", "private-state-token-redemption",
	"publickey-credentials-create", "publickey-credentials-get", "screen-wake-lock", "serial", "speaker-selection",
	"storage-access", "summarizer", "sync-xhr", "translator", "unload", "usb", "web-app-installation", "web-share",
	"window-management", "xr-spatial-tracking"}

// Checks is the standard's checks, by the names the page checks know them by (MyStandards' templates/pagechecks).
var Checks = []string{"headers_basic", "csp_strict", "trusted_types", "isolation", "permissions_policy", "reports_sent", "integrity_policy", "sandboxed", "headers_retired"}

// IntegrityPolicy is what every response says of scripts: one loaded without an integrity hash (and crossorigin, so
// it's fetched in cors mode) is refused. Enforced by Chromium 138, Firefox 145 and Safari 26 (partly); style isn't
// asked, as no engine enforces it yet (MDN's browser-compat-data, read 2026-12-05).
var IntegrityPolicy = [2]string{"Integrity-Policy", "blocked-destinations=(script)"}

var (
	basic = [][2]string{{"X-Content-Type-Options", "nosniff"}, {"X-Frame-Options", "DENY"}, {"Referrer-Policy", "no-referrer"},
		{"Cross-Origin-Resource-Policy", "same-origin"}, {"X-Permitted-Cross-Domain-Policies", "none"}, {"Origin-Agent-Cluster", "?1"},
		{"X-DNS-Prefetch-Control", "off"}}
	integrityRe = regexp.MustCompile(`^\s*blocked-destinations=\(([a-z ]*)\)`)
	isolation   = [][2]string{{"Cross-Origin-Opener-Policy", "same-origin"}, {"Cross-Origin-Embedder-Policy", "require-corp"}}
	cacheOK     = []string{"no-store", "no-cache", "private"} // (one of these in every Cache-Control)
	fetch       = []string{"script-src", "style-src", "img-src", "font-src", "connect-src", "media-src", "manifest-src", "worker-src"}
	nonceRe     = regexp.MustCompile(`^'nonce-[A-Za-z0-9+/_-]{16,}={0,2}'$`)
	hashRe      = regexp.MustCompile(`^'sha(256|384|512)-[A-Za-z0-9+/_-]{43,}={0,2}'$`)
	policyRe    = regexp.MustCompile(`^[A-Za-z0-9#=_/@.%-]+$`)
	splitRe     = regexp.MustCompile(`[,\s]+`)
)

// Options is what one response says of itself: Nonce, this response's, for its own script and style tags and its
// stylesheet links; each of the rest the sources that kind of thing may come from (for scripts and styles a hash, never
// 'self'; for the rest 'self', and data: for pictures and fonts), none where it isn't said. Form: where a form may be
// sent ('none', the default, or 'self'). Policies: the Trusted Types policies the page's scripts make (none: no script
// may hand HTML to the page at all). Cache: its Cache-Control (no-store unless said; no-cache or private with it
// otherwise). Allow: the browser features the app uses (Permissions-Policy). Page: the response is a page (HTML);
// anything else (JSON, a file, a download, an error's line) is sandboxed (a bare sandbox: opened on its own it runs nothing).
type Options struct {
	Nonce                                                      string
	Script, Style, Img, Font, Connect, Media, Manifest, Worker []string
	Form                                                       string
	Policies                                                   []string
	Cache                                                      string
	Allow                                                      []string
	HTTPS                                                      bool // (the request came over HTTPS: the Reporting API is told where reports go too)
	Page                                                       bool // (the response is a page: never sandboxed)
}

// Problem is one thing a response's headers get wrong: the check it fails, and what.
type Problem struct{ Check, What string }

func scripted(directive string) bool { return directive == "script-src" || directive == "style-src" }
func dataToo(directive string) bool  { return directive == "img-src" || directive == "font-src" }

// source is whether a directive may name this source.
// (scripts and styles by a nonce or a hash alone: never 'self', which runs any file the server serves)
func source(directive, token string) bool {
	if scripted(directive) {
		return nonceRe.MatchString(token) || hashRe.MatchString(token)
	}
	return token == "'self'" || (dataToo(directive) && token == "data:")
}

func takes(directive string) string {
	if scripted(directive) {
		return "a nonce or a hash (never 'self')"
	}
	out := "'self'"
	if dataToo(directive) {
		out += " or data:"
	}
	return out
}

func unique(in []string) []string {
	seen, out := map[string]bool{}, []string{}
	for _, s := range in {
		if !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

func policyName(name string) bool {
	return policyRe.MatchString(name) && name != "default" && name != "allow-duplicates"
}

func cached(cache string) bool {
	for _, word := range splitRe.Split(strings.ToLower(cache), -1) {
		for _, ok := range cacheOK {
			if word == ok {
				return true
			}
		}
	}
	return false
}

func csp(o Options) (string, error) {
	said := map[string][]string{"script-src": o.Script, "style-src": o.Style, "img-src": o.Img, "font-src": o.Font,
		"connect-src": o.Connect, "media-src": o.Media, "manifest-src": o.Manifest, "worker-src": o.Worker}
	if o.Nonce != "" {
		own := "'nonce-" + o.Nonce + "'"
		said["script-src"] = append([]string{own}, o.Script...)
		said["style-src"] = append([]string{own}, o.Style...)
	}
	parts := []string{"default-src 'none'"}
	for _, directive := range fetch {
		sources := said[directive]
		for _, token := range sources {
			if !source(directive, token) {
				return "", fmt.Errorf("%s %s: the standard takes %s there", directive, token, takes(directive))
			}
		}
		if len(sources) > 0 {
			parts = append(parts, directive+" "+strings.Join(unique(sources), " "))
		} else if scripted(directive) { // (scripts and styles always said, as none where there are none)
			parts = append(parts, directive+" 'none'")
		}
	}
	form := o.Form
	if form == "" {
		form = "'none'"
	}
	if form != "'none'" && form != "'self'" {
		return "", fmt.Errorf("form-action %s: 'none' or 'self'", form)
	}
	names := unique(o.Policies)
	for _, name := range names {
		if !policyName(name) {
			return "", fmt.Errorf("trusted-types %s: a policy's own name (never default, which takes any string from anywhere)", name)
		}
	}
	trusted := "'none'"
	if len(names) > 0 {
		trusted = strings.Join(names, " ")
	}
	parts = append(parts, "base-uri 'none'", "form-action "+form, "frame-ancestors 'none'", "require-trusted-types-for 'script'", "trusted-types "+trusted, "report-uri "+Reports)
	if o.HTTPS {
		parts = append(parts, "report-to "+Endpoint)
	}
	if !o.Page {
		parts = append(parts, "sandbox")
	}
	return strings.Join(parts, "; "), nil
}

func permissions(allow []string) (string, error) {
	on := map[string]bool{}
	for _, name := range allow {
		known := false
		for _, f := range Features {
			known = known || f == name
		}
		if !known {
			return "", fmt.Errorf("Permissions-Policy %s: not a feature the standard knows (%s)", name, strings.Join(Features, ", "))
		}
		on[name] = true
	}
	parts := make([]string, 0, len(Features))
	for _, name := range Features {
		if on[name] {
			parts = append(parts, name+"=(self)")
		} else {
			parts = append(parts, name+"=()")
		}
	}
	return strings.Join(parts, ", "), nil
}

// Build is what one response sends, as name and value pairs; an error for a value the standard doesn't take.
func Build(o Options) ([][2]string, error) {
	cache := o.Cache
	if cache == "" {
		cache = "no-store"
	}
	if !cached(cache) {
		return nil, fmt.Errorf("Cache-Control %s: no-store, no-cache or private (never a shared cache)", cache)
	}
	policy, err := csp(o)
	if err != nil {
		return nil, err
	}
	features, err := permissions(o.Allow)
	if err != nil {
		return nil, err
	}
	out := [][2]string{{"Content-Security-Policy", policy}}
	out = append(out, basic...)
	out = append(out, isolation...)
	out = append(out, [2]string{"Permissions-Policy", features}, IntegrityPolicy, [2]string{"Cache-Control", cache})
	if o.HTTPS {
		out = append(out, [2]string{Endpoints, Endpoint + `="` + Reports + `"`})
	}
	return out, nil
}

// Headers is what one response sends, as name and value pairs. It panics for a value the standard doesn't take: what a
// server says of itself is in its code, so a loose value is a mistake there, found the first time it runs.
func Headers(o Options) [][2]string {
	out, err := Build(o)
	if err != nil {
		panic("secureheaders: " + err.Error())
	}
	return out
}

// CSP is one response's Content-Security-Policy alone (a panic as Headers').
func CSP(o Options) string {
	out, err := csp(o)
	if err != nil {
		panic("secureheaders: " + err.Error())
	}
	return out
}

// Set puts one response's headers on it (a panic as Headers').
func Set(h http.Header, o Options) {
	for _, kv := range Headers(o) {
		h.Set(kv[0], kv[1])
	}
}

func directives(policy string) (map[string][]string, []string) {
	out, order := map[string][]string{}, []string{}
	for _, part := range strings.Split(policy, ";") {
		words := strings.Fields(part)
		if len(words) == 0 {
			continue
		}
		name := strings.ToLower(words[0])
		if _, said := out[name]; !said { // (a directive said twice: the browser takes the first)
			out[name] = words[1:]
			order = append(order, name)
		}
	}
	return out, order
}

func only(sources []string, want string) bool { return len(sources) == 1 && sources[0] == want }

func saidOr(d map[string][]string, name string) string {
	if sources, ok := d[name]; ok {
		return strings.Join(sources, " ")
	}
	return "not said"
}

// IntegrityOf is what an integrity attribute says of these bytes: "sha384-" and their SHA-384 in base64.
func IntegrityOf(body []byte) string {
	sum := sha512.Sum384(body)
	return "sha384-" + base64.StdEncoding.EncodeToString(sum[:])
}

type integrityKept struct {
	size  int64
	when  time.Time
	value string
}

var (
	integrityMu   sync.Mutex
	integritySeen = map[string]integrityKept{}
)

// Integrity is the integrity hash of a file the server serves as it is (IntegrityOf its bytes), for the <script src>
// that loads it (with crossorigin too, so the browser fetches it in cors mode and checks it: Integrity-Policy refuses a
// script without both). Read once, and again only when the file changes (its size, or when it was written).
func Integrity(path string) (string, error) {
	st, err := os.Stat(path)
	if err != nil {
		return "", err
	}
	integrityMu.Lock()
	kept, ok := integritySeen[path]
	integrityMu.Unlock()
	if ok && kept.size == st.Size() && kept.when.Equal(st.ModTime()) {
		return kept.value, nil
	}
	body, err := os.ReadFile(path) // #nosec G304 -- (a file of the app's own that it serves: the caller's path, never a request's)
	if err != nil {
		return "", err
	}
	value := IntegrityOf(body)
	integrityMu.Lock()
	integritySeen[path] = integrityKept{st.Size(), st.ModTime(), value}
	integrityMu.Unlock()
	return value, nil
}

// Retired is a header, or a part of one, that no response sends (headers_retired): Part "" for the whole header, else a
// Content-Security-Policy directive, a Permissions-Policy or Document-Policy feature, or an Accept-CH hint.
type Retired struct{ Header, Part, Why, Instead string }

// NotSent is what no response sends: headers browsers dropped or MDN's browser-compat-data marks deprecated
// (http.headers, 8.1.12, read 2026-12-05), and the few left out because they cause trouble for no gain. Server and
// X-Powered-By aren't here: software_unnamed holds them. The same list as secureheaders.py's NOT_SENT.
var NotSent = []Retired{
	{"X-XSS-Protection", "", "the XSS auditor it switched on is gone from every browser (Chromium 78), and its filter could be used to cut a page's own scripts out", "Content-Security-Policy, scripts by nonce or hash"},
	{"Expect-CT", "", "Certificate Transparency is required of every certificate now, and Chromium dropped the header (107)", "nothing: browsers check Certificate Transparency themselves"},
	{"Public-Key-Pins", "", "removed from Chromium and Firefox (72): one wrong pin locked a site's visitors out for months", "nothing: Certificate Transparency does the job"},
	{"Public-Key-Pins-Report-Only", "", "removed with Public-Key-Pins (Chromium and Firefox 72)", "nothing: Certificate Transparency does the job"},
	{"Feature-Policy", "", "replaced by Permissions-Policy, which has another syntax; a browser that reads both lets Permissions-Policy win", "Permissions-Policy"},
	{"X-Content-Security-Policy", "", "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"},
	{"X-WebKit-CSP", "", "a prefixed policy from before the standard: browsers ignore it, or an old one applies an old rule set", "Content-Security-Policy"},
	{"P3P", "", "a privacy policy in code that only Internet Explorer ever read", "nothing"},
	{"Access-Control-Allow-Private-Network", "", "Private Network Access's preflight answer: Chromium dropped Private Network Access for Local Network Access, a permission the user grants", "nothing: Local Network Access asks the user (Permissions-Policy local-network-access)"},
	{"Report-To", "", "the first Reporting API header, deprecated", "Reporting-Endpoints"},
	{"Warning", "", "deprecated by HTTP caching (RFC 9111): nothing reads it", "nothing"},
	{"Pragma", "", "HTTP/1.0's no-cache, deprecated by HTTP caching (RFC 9111)", "Cache-Control"},
	{"Content-DPR", "", "an image's density as a response header: deprecated and gone from Chromium", "srcset or image-set()"},
	{"Attribution-Reporting-Register-Source", "", "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"},
	{"Attribution-Reporting-Register-Trigger", "", "the Attribution Reporting API: deprecated, and Chromium took it out (152)", "nothing"},
	{"Observe-Browsing-Topics", "", "the Topics API: deprecated", "nothing"},
	{"Accept-CH", "dpr", "a client hint deprecated for its Sec-CH- name", "Sec-CH-DPR"},
	{"Accept-CH", "width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Width"},
	{"Accept-CH", "viewport-width", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Viewport-Width"},
	{"Accept-CH", "device-memory", "a client hint deprecated for its Sec-CH- name", "Sec-CH-Device-Memory"},
	{"Accept-CH", "content-dpr", "a client hint deprecated, and gone from Chromium", "srcset or image-set()"},
	{"Content-Security-Policy", "block-all-mixed-content", "deprecated: browsers upgrade or block mixed content on their own", "nothing: the standard loads nothing from elsewhere"},
	{"Content-Security-Policy", "prefetch-src", "never standard, and taken out of the spec", "default-src 'none' covers it"},
	{"Content-Security-Policy", "plugin-types", "plugins are gone from every browser, and the directive with them", "object-src 'none', or default-src 'none'"},
	{"Content-Security-Policy", "report-uri", "deprecated for report-to: held over HTTPS only, as over plain HTTP a browser takes no report-to and one named silences report-uri", "report-to csp, with Reporting-Endpoints, beside report-uri"},
	{"Content-Security-Policy", "webrtc", "no engine enforces it (MDN, read 2026-12-05), and Chromium says so on every page: Unrecognized Content-Security-Policy directive", "nothing: connect-src and Permissions-Policy hold what a page reaches"},
	{"Document-Policy", "force-load-at-top", "it starts every reload at the top and stops #fragment links scrolling, so a reload loses its place (the page checks' survives_reload)", "nothing"},
	{"Permissions-Policy", "browsing-topics", "Chromium doesn't know it, and says so on every page (Unrecognized feature); MDN marks it deprecated", "nothing: the feature is gone"},
	{"Permissions-Policy", "attribution-reporting", "Chromium took the API out (152) and says Unrecognized feature on every page; MDN marks it deprecated", "nothing: the feature is gone"},
	{"Permissions-Policy", "shared-storage", "Chromium says Unrecognized feature on every page", "nothing"},
	{"Permissions-Policy", "shared-storage-select-url", "Chromium says Unrecognized feature on every page", "nothing"},
	{"Permissions-Policy", "join-ad-interest-group", "Chromium says Unrecognized feature on every page", "nothing"},
	{"Permissions-Policy", "run-ad-auction", "Chromium says Unrecognized feature on every page", "nothing"},
	{"Permissions-Policy", "interest-cohort", "FLoC, long gone: Chromium says Unrecognized feature on every page", "nothing"},
}

func retiredParts(header, value string) map[string]bool {
	out := map[string]bool{}
	switch header {
	case "content-security-policy":
		d, _ := directives(value)
		for k := range d {
			out[k] = true
		}
	case "permissions-policy", "document-policy":
		for _, p := range strings.Split(value, ",") {
			name, _, _ := strings.Cut(strings.TrimSpace(p), "=")
			if name = strings.ToLower(strings.TrimSpace(name)); name != "" {
				out[name] = true
			}
		}
	default:
		for _, p := range strings.Split(value, ",") {
			if p = strings.ToLower(strings.TrimSpace(p)); p != "" {
				out[p] = true
			}
		}
	}
	return out
}

// RetiredSent is what a response sends that NotSent names, as headers_retired problems. https: it came over HTTPS,
// where report-uri without report-to is held too.
func RetiredSent(h http.Header, https bool) []Problem {
	out := []Problem{}
	for _, r := range NotSent {
		values := h.Values(r.Header)
		if len(values) == 0 {
			continue
		}
		if r.Part == "" {
			out = append(out, Problem{"headers_retired", fmt.Sprintf("%s sent (%s; instead: %s)", r.Header, r.Why, r.Instead)})
			continue
		}
		parts := map[string]bool{}
		for _, v := range values {
			for k := range retiredParts(strings.ToLower(r.Header), strings.TrimSpace(v)) {
				parts[k] = true
			}
		}
		if !parts[r.Part] {
			continue
		}
		extra := ""
		if r.Part == "report-uri" {
			if !https || parts["report-to"] {
				continue
			}
			extra = " without report-to"
		}
		out = append(out, Problem{"headers_retired", fmt.Sprintf("%s: %s%s (%s; instead: %s)", r.Header, r.Part, extra, r.Why, r.Instead)})
	}
	return out
}

// ProblemsOver is Problems for a response that came over HTTPS (https true) or not: report-uri alone is held over HTTPS.
func ProblemsOver(h http.Header, https bool) []Problem {
	return append(problems(h), RetiredSent(h, https)...)
}

// Problems is what a response's headers get wrong by the standard; none where they hold to it. A header sent twice is
// taken as the browser takes it: its values joined (a second Content-Security-Policy could only tighten the first, but
// says the server sends headers from two places: said). A response is a page where its Content-Type says HTML; any
// other, or one that says none, is held to being sandboxed. (Over HTTPS: ProblemsOver.)
func Problems(h http.Header) []Problem { return ProblemsOver(h, false) }

func problems(h http.Header) []Problem {
	out := []Problem{}
	one := func(name string) (string, bool) {
		values := []string{}
		for _, v := range h.Values(name) {
			values = append(values, strings.TrimSpace(v))
		}
		return strings.Join(values, ", "), len(values) > 0
	}
	sent := func(have string, ok bool) string {
		if !ok {
			return "not sent"
		}
		return have
	}
	for _, kv := range basic {
		have, ok := one(kv[0])
		if !ok || !strings.EqualFold(have, kv[1]) {
			out = append(out, Problem{"headers_basic", fmt.Sprintf("%s: %s (the standard: %s)", kv[0], sent(have, ok), kv[1])})
		}
	}
	if have, ok := one("Cache-Control"); !ok || !cached(have) {
		out = append(out, Problem{"headers_basic", fmt.Sprintf("Cache-Control: %s (the standard: no-store, no-cache or private)", sent(have, ok))})
	}
	for _, kv := range isolation {
		have, ok := one(kv[0])
		if !ok || strings.ToLower(have) != kv[1] {
			out = append(out, Problem{"isolation", fmt.Sprintf("%s: %s (the standard: %s)", kv[0], sent(have, ok), kv[1])})
		}
	}

	policies := h.Values("Content-Security-Policy")
	if len(policies) == 0 {
		out = append(out, Problem{"csp_strict", "Content-Security-Policy: not sent"}, Problem{"trusted_types", "Content-Security-Policy: not sent"},
			Problem{"reports_sent", "Content-Security-Policy: not sent"})
	} else {
		if len(policies) > 1 {
			out = append(out, Problem{"csp_strict", "Content-Security-Policy: sent twice (one, from the one place that builds it)"})
		}
		d, order := directives(policies[0])
		for _, directive := range []string{"default-src", "base-uri", "frame-ancestors"} {
			if !only(d[directive], "'none'") {
				out = append(out, Problem{"csp_strict", fmt.Sprintf("Content-Security-Policy: %s %s (the standard: %s 'none')", directive, saidOr(d, directive), directive)})
			}
		}
		if !only(d["form-action"], "'none'") && !only(d["form-action"], "'self'") {
			out = append(out, Problem{"csp_strict", fmt.Sprintf("Content-Security-Policy: form-action %s (the standard: 'none' or 'self')", saidOr(d, "form-action"))})
		}
		for _, directive := range order {
			sources := d[directive]
			switch directive {
			case "default-src", "base-uri", "frame-ancestors", "form-action", "require-trusted-types-for", "trusted-types", "report-uri", "report-to", "sandbox":
				continue
			}
			if only(sources, "'none'") { // (anything turned off outright is as tight as it gets)
				continue
			}
			known := false
			for _, f := range fetch {
				known = known || f == directive
			}
			if !known {
				out = append(out, Problem{"csp_strict", fmt.Sprintf("Content-Security-Policy: %s %s (not a directive the standard takes, but as 'none')", directive, strings.Join(sources, " "))})
				continue
			}
			for _, token := range sources {
				if !source(directive, token) {
					out = append(out, Problem{"csp_strict", fmt.Sprintf("Content-Security-Policy: %s %s (the standard: %s)", directive, token, takes(directive))})
				}
			}
		}
		if !only(d["require-trusted-types-for"], "'script'") {
			out = append(out, Problem{"trusted_types", "Content-Security-Policy: require-trusted-types-for 'script' not said"})
		}
		names := d["trusted-types"]
		if len(names) == 0 {
			out = append(out, Problem{"trusted_types", "Content-Security-Policy: trusted-types not said (the policies a script may make, or 'none')"})
		} else if !only(names, "'none'") {
			for _, name := range names {
				if !policyName(name) {
					out = append(out, Problem{"trusted_types", fmt.Sprintf("Content-Security-Policy: trusted-types %s (a policy's own name: never default, a wildcard or 'allow-duplicates')", name)})
				}
			}
		}
		if !only(d["report-uri"], Reports) {
			out = append(out, Problem{"reports_sent", fmt.Sprintf("Content-Security-Policy: report-uri %s (the standard: report-uri %s, the server's own)", saidOr(d, "report-uri"), Reports)})
		}
		where, sentWhere := one(Endpoints)
		if _, said := d["report-to"]; said || sentWhere { // (HTTPS's: the pair of them, naming the same address, or neither)
			if !only(d["report-to"], Endpoint) || where != Endpoint+`="`+Reports+`"` {
				out = append(out, Problem{"reports_sent", fmt.Sprintf("Content-Security-Policy: report-to %s, %s: %s (over HTTPS, the standard: report-to %s and %s: %s=\"%s\"; over HTTP neither, as report-to silences report-uri there)",
					saidOr(d, "report-to"), Endpoints, sent(where, sentWhere), Endpoint, Endpoints, Endpoint, Reports)})
			}
		}
		// (a page's own script runs, so it's never sandboxed; what isn't a page is, bare, so opened on its own it runs nothing)
		ctype, _ := one("Content-Type")
		page := strings.ToLower(strings.TrimSpace(strings.Split(ctype, ";")[0])) == "text/html"
		box, boxed := d["sandbox"]
		said := strings.TrimSpace("sandbox " + strings.Join(box, " "))
		if page && boxed {
			out = append(out, Problem{"sandboxed", fmt.Sprintf("Content-Security-Policy: %s on a page (the standard: a page is never sandboxed)", said)})
		} else if !page && (!boxed || len(box) > 0) {
			if !boxed {
				said = "no sandbox"
			}
			out = append(out, Problem{"sandboxed", fmt.Sprintf("Content-Security-Policy: %s on a response that isn't a page (the standard: a bare sandbox, so opened on its own it runs nothing)", said)})
		}
	}

	want, sentWant := one(IntegrityPolicy[0])
	blocked := integrityRe.FindStringSubmatch(want)
	script := false
	if blocked != nil {
		for _, dest := range strings.Fields(blocked[1]) {
			script = script || dest == "script"
		}
	}
	if !script {
		out = append(out, Problem{"integrity_policy", fmt.Sprintf("%s: %s (the standard: %s)", IntegrityPolicy[0], sent(want, sentWant), IntegrityPolicy[1])})
	}

	policy, ok := one("Permissions-Policy")
	if !ok {
		return append(out, Problem{"permissions_policy", "Permissions-Policy: not sent"})
	}
	said, order := map[string]string{}, []string{}
	for _, part := range strings.Split(policy, ",") {
		name, value, eq := strings.Cut(strings.TrimSpace(part), "=")
		if eq {
			name = strings.ToLower(strings.TrimSpace(name))
			if _, again := said[name]; !again {
				order = append(order, name)
			}
			said[name] = strings.TrimSpace(value)
		}
	}
	for _, name := range Features {
		if _, ok := said[name]; !ok {
			out = append(out, Problem{"permissions_policy", fmt.Sprintf("Permissions-Policy: %s not said (the standard: %s=())", name, name)})
		}
	}
	for _, name := range order {
		if value := said[name]; value != "()" && value != "(self)" && value != "self" {
			out = append(out, Problem{"permissions_policy", fmt.Sprintf("Permissions-Policy: %s=%s (the standard: () or (self))", name, value)})
		}
	}
	return out
}

var controlRe = regexp.MustCompile(`[\x00-\x1f\x{7f}-\x{9f}\x{2028}\x{2029}]+`)

// (a report's fields, as a browser names them by report-uri and by the Reporting API: what broke, which rule, where)
var reportFields = [][]string{{"rule", "effective-directive", "effectiveDirective", "violated-directive"}, {"blocked", "blocked-uri", "blockedURL"},
	{"page", "document-uri", "documentURL"}, {"file", "source-file", "sourceFile"}, {"line", "line-number", "lineNumber"}}

// short is one field of a report, safe to log: a line of its own (no control character), no address's query or
// fragment (a one-time code, a search), at most 200 characters.
func short(value string) string {
	text := strings.TrimSpace(controlRe.ReplaceAllString(value, " "))
	if i := strings.IndexAny(text, "?#"); i >= 0 {
		text = text[:i]
	}
	if r := []rune(text); len(r) > 200 {
		text = string(r[:200])
	}
	return text
}

// Reported is a browser's report of a rule broken (the body POSTed to Reports), as one line to log: which rule, what
// it stopped, on which page (and the file and line, where the browser says). False for what's no report: too big, not
// JSON, not the shape a browser sends, nothing in it.
func Reported(body []byte) (string, bool) {
	if len(body) > ReportMax || !utf8.Valid(body) {
		return "", false
	}
	dec := json.NewDecoder(bytes.NewReader(body))
	dec.UseNumber()
	var got any
	if dec.Decode(&got) != nil || dec.More() {
		return "", false
	}
	var report map[string]any
	switch v := got.(type) {
	case []any: // (the Reporting API: a list, each {"type": "csp-violation", "body": {…}})
		for _, r := range v {
			if one, ok := r.(map[string]any); ok && one["type"] == "csp-violation" {
				report, _ = one["body"].(map[string]any)
				break
			}
		}
	case map[string]any:
		report, _ = v["csp-report"].(map[string]any)
	}
	if report == nil {
		return "", false
	}
	said := map[string]string{}
	for _, field := range reportFields {
		for _, key := range field[1:] {
			text := ""
			switch v := report[key].(type) {
			case string:
				text = v
			case json.Number:
				if _, err := strconv.ParseInt(v.String(), 10, 64); err == nil {
					text = v.String()
				}
			}
			if text != "" {
				if cut := short(text); cut != "" {
					said[field[0]] = cut
				}
				break
			}
		}
	}
	if said["rule"] == "" {
		return "", false
	}
	blocked := said["blocked"]
	if blocked == "" {
		blocked = "something of the page's own"
	}
	line := said["rule"] + " stopped " + blocked
	if said["page"] != "" {
		line += " on " + said["page"]
	}
	if said["file"] != "" {
		line += " (" + said["file"]
		if said["line"] != "" {
			line += ":" + said["line"]
		}
		line += ")"
	}
	return line, true
}

// ReportsTaker takes a server's reports: Take(body) is the line to log for one, or false where there's nothing to
// log — no report, or more than Most in Every (a page stuck breaking a rule, somebody filling the log: the rest are
// counted, and the next one logged says how many went unsaid). Recent is the last fifty.
type ReportsTaker struct {
	Most  int
	Every time.Duration
	Clock func() time.Time // (time.Now unless a test says)

	mu     sync.Mutex
	times  []time.Time
	unsaid int
	recent []string
}

// NewReports is a taker of twenty reports a minute.
func NewReports() *ReportsTaker { return &ReportsTaker{Most: 20, Every: time.Minute} }

// Take is one report's body: its line to log, or false.
func (r *ReportsTaker) Take(body []byte) (string, bool) {
	line, ok := Reported(body)
	if !ok {
		return "", false
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	now := time.Now()
	if r.Clock != nil {
		now = r.Clock()
	}
	for len(r.times) > 0 && now.Sub(r.times[0]) >= r.Every {
		r.times = r.times[1:]
	}
	if len(r.times) >= r.Most {
		r.unsaid++
		return "", false
	}
	r.times = append(r.times, now)
	if r.unsaid > 0 {
		line += fmt.Sprintf(" (and %d more before it, not said: more than %d in %s seconds)", r.unsaid, r.Most, strconv.FormatFloat(r.Every.Seconds(), 'g', -1, 64))
		r.unsaid = 0
	}
	r.recent = append(r.recent, line)
	if len(r.recent) > 50 {
		r.recent = r.recent[len(r.recent)-50:]
	}
	return line, true
}

// Recent is the last fifty lines taken.
func (r *ReportsTaker) Recent() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]string{}, r.recent...)
}

// How long a sender is waited for, and how many connections a server holds (secureheaders.py says why). Patience: a
// request's time to arrive, from the connection's start or the last answer; each Rate bytes of a body that have come
// buy a second more. Most: the connections held at once; one more is closed as it's made.
const (
	Patience = 10 * time.Second
	Rate     = 64 << 10
	Most     = 256
)

// bodyPatience is Patience, as a body is given it (a test has its own).
var bodyPatience = Patience

// timedBody is a request's body, read with patience that runs out: each read waits only as long as the body has
// left, and the connection's deadline is taken off again after it (a deadline left on would end a handler's
// context when it passed).
type timedBody struct {
	io.ReadCloser
	rc    *http.ResponseController
	until time.Time
}

func (b *timedBody) Read(p []byte) (int, error) {
	if !time.Now().Before(b.until) {
		return 0, fmt.Errorf("the request's body took too long to arrive")
	}
	if b.rc.SetReadDeadline(b.until) != nil {
		return b.ReadCloser.Read(p) // (a connection that takes no deadline: read as it comes)
	}
	n, err := b.ReadCloser.Read(p)
	b.rc.SetReadDeadline(time.Time{})
	b.until = b.until.Add(time.Duration(n) * time.Second / Rate)
	return n, err
}

// Bound makes srv hold no connection that isn't sending: a request's head has Patience to arrive in, a connection
// that says nothing (new, or idle after an answer) is closed after as long, a head is 64 KiB at most, and a body is
// read with the same patience, a second more for each Rate bytes that have come. Call it once srv.Handler is set.
func Bound(srv *http.Server) {
	srv.ReadHeaderTimeout, srv.IdleTimeout, srv.MaxHeaderBytes = Patience, Patience, 64<<10
	next := srv.Handler
	if next == nil {
		next = http.DefaultServeMux
	}
	srv.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Body == nil || r.Body == http.NoBody {
			next.ServeHTTP(w, r)
			return
		}
		body := &timedBody{ReadCloser: r.Body, rc: http.NewResponseController(w), until: time.Now().Add(bodyPatience)}
		r.Body = body
		held := &timedWriter{ResponseWriter: w, body: body}
		next.ServeHTTP(held, r)
		held.drain()
	})
}

// drained is how much of a body nobody read is read and dropped before the answer (what net/http does itself, with
// no patience: it would wait on a body that stopped arriving for as long as the sender liked).
const drained = 256 << 10

// timedWriter is the answer to a request with a body: before its first byte goes, what's left of the body is read
// and dropped with the body's own patience, so net/http, which reads it then too, finds nothing left to wait on.
type timedWriter struct {
	http.ResponseWriter
	body *timedBody
	once sync.Once
}

func (w *timedWriter) drain() {
	w.once.Do(func() {
		n, err := io.CopyN(io.Discard, w.body, drained+1)
		if err == io.EOF {
			return
		}
		// (more than is dropped, or it stopped arriving: the connection ends with this answer, and what net/http
		// still reads of it waits no longer than the body had left — none, where its time is up)
		w.Header().Set("Connection", "close")
		until := w.body.until
		if n <= drained {
			until = time.Now()
		}
		w.body.rc.SetReadDeadline(until)
	})
}

func (w *timedWriter) WriteHeader(status int) { w.drain(); w.ResponseWriter.WriteHeader(status) }

func (w *timedWriter) Write(p []byte) (int, error) { w.drain(); return w.ResponseWriter.Write(p) }

// Flush sends what's written so far (a handler that streams asks for it by this name).
func (w *timedWriter) Flush() { w.drain(); http.NewResponseController(w.ResponseWriter).Flush() }

// Unwrap is the writer underneath, for http.ResponseController.
func (w *timedWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }

type cappedListener struct {
	net.Listener
	mu   sync.Mutex
	open int
	most int
}

type cappedConn struct {
	net.Conn
	once sync.Once
	l    *cappedListener
}

func (c *cappedConn) Close() error {
	c.once.Do(func() { c.l.mu.Lock(); c.l.open--; c.l.mu.Unlock() })
	return c.Conn.Close()
}

// Accept is the next connection the server takes: one made while it holds its most is closed as it's made.
func (l *cappedListener) Accept() (net.Conn, error) {
	for {
		c, err := l.Listener.Accept()
		if err != nil {
			return nil, err
		}
		l.mu.Lock()
		full := l.open >= l.most
		if !full {
			l.open++
		}
		l.mu.Unlock()
		if full {
			c.Close()
			continue
		}
		return &cappedConn{Conn: c, l: l}, nil
	}
}

// Capped is l, holding no more than most connections at once: one more is closed as it's made.
func Capped(l net.Listener, most int) net.Listener { return &cappedListener{Listener: l, most: most} }

// ---------------------------------------------------------------- HTTPS of the app's own
// Off unless the app asks. Its certificate is signed by an authority made beside it (a browser's computer is given the
// authority's certificate to trust, once), and the authority may sign only for the local network: its certificate's
// name constraints are LocalNames, LocalNets, the names it was made for and the network's own domains it was told of (a
// router's: one word each), so its key, were it ever taken, signs for no bank and no mail. The certificate is made again RenewDays before it ends, or when the server's names change (the
// authority only when a name isn't one it may sign).
const (
	AuthorityDays   = 3650
	CertificateDays = 397
	RenewDays       = 30
)

// LocalNames and LocalNets are what every authority may sign for.
var (
	LocalNames = []string{"localhost", "local", "lan", "home", "home.arpa", "internal", "localdomain"}
	LocalNets  = []string{"127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10"}
	dnsName    = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$`)
)

// Made is the app's own HTTPS certificate: Cert, the certificate's file (what the server sends); Key, its key's;
// Authority, the authority's certificate (what a browser's computer is given to trust); Names, what it's for; Left,
// the names it couldn't be for (an address that isn't a local one); New, what was made this time ("authority",
// "certificate": none when all of it still held).
type Made struct {
	Cert, Key, Authority string
	Names, Left, New     []string
}

func localNets() []*net.IPNet {
	out := []*net.IPNet{}
	for _, n := range LocalNets {
		_, parsed, _ := net.ParseCIDR(n)
		out = append(out, parsed)
	}
	return out
}

func local(ip net.IP) bool {
	for _, n := range localNets() {
		if (ip.To4() != nil) == (n.IP.To4() != nil) && n.Contains(ip) {
			return true
		}
	}
	return false
}

func signable(dns, permitted []string) bool {
	for _, name := range dns {
		ok := false
		for _, p := range permitted {
			ok = ok || name == p || strings.HasSuffix(name, "."+p)
		}
		if !ok {
			return false
		}
	}
	return true
}

func writeNew(path string, data []byte, mode os.FileMode) error {
	tmp := path + ".new"
	f, err := os.OpenFile(tmp, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, mode) // #nosec G304 -- (the app's own folder for its certificate)
	if err != nil {
		return err
	}
	_, err = f.Write(data)
	if cerr := f.Close(); err == nil {
		err = cerr
	}
	if err == nil {
		err = os.Chmod(tmp, mode)
	}
	if err == nil {
		err = os.Rename(tmp, path)
	}
	return err
}

func readCert(path string) *x509.Certificate {
	src, err := os.ReadFile(path) // #nosec G304 -- (the app's own folder for its certificate)
	if err != nil {
		return nil
	}
	block, _ := pem.Decode(src)
	if block == nil {
		return nil
	}
	cert, err := x509.ParseCertificate(block.Bytes)
	if err != nil {
		return nil
	}
	return cert
}

func readKey(path string) *ecdsa.PrivateKey {
	src, err := os.ReadFile(path) // #nosec G304 -- (the app's own folder for its certificate)
	if err != nil {
		return nil
	}
	block, _ := pem.Decode(src)
	if block == nil {
		return nil
	}
	key, err := x509.ParseECPrivateKey(block.Bytes)
	if err != nil {
		return nil
	}
	return key
}

func newKey() (*ecdsa.PrivateKey, []byte, []byte, error) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, nil, nil, err
	}
	der, err := x509.MarshalECPrivateKey(key)
	if err != nil {
		return nil, nil, nil, err
	}
	pub, err := x509.MarshalPKIXPublicKey(&key.PublicKey)
	if err != nil {
		return nil, nil, nil, err
	}
	id := sha1.Sum(pub) // #nosec G401 -- (a key's identifier, not a secret's keeper)
	return key, pem.EncodeToMemory(&pem.Block{Type: "EC PRIVATE KEY", Bytes: der}), id[:], nil
}

func serial() *big.Int {
	n, _ := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 127))
	return n.Add(n, big.NewInt(1))
}

// Certificate is the app's own HTTPS certificate for names (every name and address its server is reached by;
// localhost and this computer's own are always among them), kept in folder and made only when it must be. app: what
// the certificate says it's for. suffixes: the local network's own domains (a router's, such as "lan" or "home"; one
// word each, others are left out) that a new authority may sign under too, so a name under one learnt later needs no
// new authority (none is made for them alone: one already trusted is kept).
func Certificate(folder string, names []string, app string, suffixes ...string) (Made, error) {
	if app == "" {
		app = "This app"
	}
	seenDNS, seenIP := map[string]bool{}, map[string]bool{}
	out := Made{Cert: filepath.Join(folder, "server.crt"), Key: filepath.Join(folder, "server.key"), Authority: filepath.Join(folder, "authority.crt")}
	authorityKey, said := filepath.Join(folder, "authority.key"), filepath.Join(folder, "https.json")
	dns, ips := []string{}, []string{}
	for _, raw := range append(append([]string{}, names...), "localhost", "127.0.0.1", "::1") {
		name := strings.TrimSuffix(strings.Trim(strings.ToLower(strings.TrimSpace(raw)), "[]"), ".")
		if ip := net.ParseIP(strings.SplitN(name, "%", 2)[0]); ip != nil {
			if !local(ip) {
				out.Left = append(out.Left, ip.String())
			} else if !seenIP[ip.String()] {
				seenIP[ip.String()] = true
				ips = append(ips, ip.String())
			}
		} else if dnsName.MatchString(name) && len(name) <= 253 && !seenDNS[name] {
			seenDNS[name] = true
			dns = append(dns, name)
		}
	}
	sort.Strings(dns)
	sort.Strings(ips)
	wide := []string{}
	for _, raw := range suffixes {
		name := strings.TrimSuffix(strings.ToLower(strings.TrimSpace(raw)), ".")
		if dnsName.MatchString(name) && !strings.Contains(name, ".") {
			wide = append(wide, name)
		}
	}
	out.Names = append(append([]string{}, dns...), ips...)
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return out, fmt.Errorf("the folder for the HTTPS certificate can't be made (%s): %w", folder, err)
	}
	var kept struct {
		Names     [][]string `json:"names"`
		Permitted []string   `json:"permitted"`
	}
	if src, err := os.ReadFile(said); err == nil { // #nosec G304 -- (the app's own folder for its certificate)
		_ = json.Unmarshal(src, &kept)
	}
	soon := time.Now().Add(RenewDays * 24 * time.Hour)
	authority, signer := readCert(out.Authority), readKey(authorityKey)
	if authority == nil || signer == nil || len(kept.Permitted) == 0 || authority.NotAfter.Before(soon) || !signable(dns, kept.Permitted) {
		permitted := map[string]bool{}
		for _, n := range append(append(append([]string{}, LocalNames...), wide...), dns...) {
			permitted[n] = true
		}
		kept.Permitted = kept.Permitted[:0]
		for n := range permitted {
			kept.Permitted = append(kept.Permitted, n)
		}
		sort.Strings(kept.Permitted)
		key, keyPEM, id, err := newKey()
		if err != nil {
			return out, err
		}
		name := make([]byte, 3)
		_, _ = rand.Read(name)
		tmpl := &x509.Certificate{SerialNumber: serial(), Subject: pkix.Name{Organization: []string{app}, CommonName: app + " local authority " + hex.EncodeToString(name)},
			NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(AuthorityDays * 24 * time.Hour), IsCA: true, BasicConstraintsValid: true,
			MaxPathLen: 0, MaxPathLenZero: true, KeyUsage: x509.KeyUsageCertSign | x509.KeyUsageCRLSign, SubjectKeyId: id,
			PermittedDNSDomainsCritical: true, PermittedDNSDomains: kept.Permitted, PermittedIPRanges: localNets()}
		der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
		if err != nil {
			return out, err
		}
		if err := writeNew(authorityKey, keyPEM, 0o600); err != nil {
			return out, fmt.Errorf("the HTTPS certificate couldn't be written in %s: %w", folder, err)
		}
		if err := writeNew(out.Authority, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), 0o644); err != nil { // #nosec G306 -- (a certificate: what's handed out)
			return out, fmt.Errorf("the HTTPS certificate couldn't be written in %s: %w", folder, err)
		}
		authority, _ = x509.ParseCertificate(der)
		signer = key
		out.New = append(out.New, "authority")
	}
	same := len(kept.Names) == 2 && strings.Join(kept.Names[0], ",") == strings.Join(dns, ",") && strings.Join(kept.Names[1], ",") == strings.Join(ips, ",")
	cert := readCert(out.Cert)
	if len(out.New) > 0 || !same || cert == nil || readKey(out.Key) == nil || cert.NotAfter.Before(soon) {
		key, keyPEM, id, err := newKey()
		if err != nil {
			return out, err
		}
		tmpl := &x509.Certificate{SerialNumber: serial(), Subject: pkix.Name{Organization: []string{app}, CommonName: app},
			NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(CertificateDays * 24 * time.Hour), BasicConstraintsValid: true,
			KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}, SubjectKeyId: id, DNSNames: dns}
		for _, ip := range ips {
			tmpl.IPAddresses = append(tmpl.IPAddresses, net.ParseIP(ip))
		}
		der, err := x509.CreateCertificate(rand.Reader, tmpl, authority, &key.PublicKey, signer)
		if err != nil {
			return out, err
		}
		// (key first: a server that reads between the two finds a pair that doesn't match and keeps its last)
		if err := writeNew(out.Key, keyPEM, 0o600); err != nil {
			return out, fmt.Errorf("the HTTPS certificate couldn't be written in %s: %w", folder, err)
		}
		if err := writeNew(out.Cert, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), 0o644); err != nil { // #nosec G306 -- (a certificate: what's handed out)
			return out, fmt.Errorf("the HTTPS certificate couldn't be written in %s: %w", folder, err)
		}
		out.New = append(out.New, "certificate")
	}
	if len(out.New) > 0 {
		kept.Names = [][]string{dns, ips}
		src, _ := json.Marshal(kept)
		if err := writeNew(said, src, 0o600); err != nil {
			return out, fmt.Errorf("the HTTPS certificate couldn't be written in %s: %w", folder, err)
		}
	}
	return out, nil
}

// sniffed is a connection whose first bytes say whether it's TLS: one that isn't (a plain HTTP request on an HTTPS
// port) is sent on to https:// at the same host and path, and ended.
type sniffed struct {
	net.Conn
	seen bool
}

var (
	plainHost = regexp.MustCompile(`^([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(:\d{1,5})?$`)
	plainPath = regexp.MustCompile(`^/[!-~]*$`)
)

func (c *sniffed) Read(p []byte) (int, error) {
	if c.seen || len(p) == 0 {
		return c.Conn.Read(p)
	}
	c.seen = true
	_ = c.Conn.SetReadDeadline(time.Now().Add(Patience))
	n, err := c.Conn.Read(p)
	_ = c.Conn.SetReadDeadline(time.Time{})
	if n == 0 || p[0] == 0x16 { // (a TLS hello)
		return n, err
	}
	head := append([]byte{}, p[:n]...)
	_ = c.Conn.SetReadDeadline(time.Now().Add(Patience))
	for !bytes.Contains(head, []byte("\r\n\r\n")) && len(head) < 8192 {
		more := make([]byte, 4096)
		m, err := c.Conn.Read(more)
		head = append(head, more[:m]...)
		if err != nil {
			break
		}
	}
	answer, body := "HTTP/1.1 400 Bad Request\r\n", "This server answers over HTTPS only.\n"
	if r, err := http.ReadRequest(bufio.NewReader(bytes.NewReader(head))); err == nil {
		if path := r.RequestURI; plainHost.MatchString(r.Host) && plainPath.MatchString(path) && !strings.HasPrefix(path, "//") {
			answer, body = "HTTP/1.1 308 Permanent Redirect\r\nLocation: https://"+r.Host+path+"\r\n", "This server answers over HTTPS.\n"
		}
	}
	_ = c.Conn.SetWriteDeadline(time.Now().Add(Patience))
	_, _ = io.WriteString(c.Conn, answer+"Content-Type: text/plain; charset=utf-8\r\nContent-Length: "+strconv.Itoa(len(body))+
		"\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n"+body)
	return 0, errors.New("a plain HTTP request on the HTTPS port: sent on to https://")
}

type sniffing struct{ net.Listener }

func (l sniffing) Accept() (net.Conn, error) {
	c, err := l.Listener.Accept()
	if err != nil {
		return nil, err
	}
	return &sniffed{Conn: c}, nil
}

// Secured is listener answering HTTPS with the certificate at cert and its key at key (Certificate's), TLS 1.2 and up:
// the files are read again when they change, so a certificate made anew is served without a restart, and a plain HTTP
// request on the same port is sent on to https://. An error where the pair can't be read now. (A handshake has the
// server's ReadHeaderTimeout, which Bound sets.) Over a capped listener, never under one: Secured(Capped(listener,
// Most), cert, key), so the server sees each connection is TLS.
func Secured(listener net.Listener, cert, key string) (net.Listener, error) {
	conf, err := securedConfig(cert, key)
	if err != nil {
		return nil, err
	}
	return tls.NewListener(sniffing{listener}, conf), nil
}

// securedConfig is what Secured and SecuredOrPlain answer TLS with: TLS 1.2 and up, the pair at cert and key read
// again when the files change.
func securedConfig(cert, key string) (*tls.Config, error) {
	var mu sync.Mutex
	var have *tls.Certificate
	var stamp string
	load := func() (*tls.Certificate, error) {
		mu.Lock()
		defer mu.Unlock()
		now := ""
		for _, path := range []string{cert, key} {
			if info, err := os.Stat(path); err == nil {
				now += info.ModTime().String() + strconv.FormatInt(info.Size(), 10)
			}
		}
		if have == nil || now != stamp {
			pair, err := tls.LoadX509KeyPair(cert, key)
			if err != nil {
				if have != nil { // (caught between the two files being written: the last pair, till both are there)
					return have, nil
				}
				return nil, err
			}
			have, stamp = &pair, now
		}
		return have, nil
	}
	if _, err := load(); err != nil {
		return nil, err
	}
	return &tls.Config{MinVersion: tls.VersionTLS12, GetCertificate: func(*tls.ClientHelloInfo) (*tls.Certificate, error) { return load() }}, nil
}

// SecuredOrPlain is Secured, but a plain HTTP request on the port is handed to the server to answer (HTTPS(r, …) is
// false for it), which then says what plain HTTP is given: a page that helps a device trust the authority before it's
// sent on, say, and nothing that's signed in. Each connection's first byte has Patience to arrive in, in a goroutine of
// its own; one that sends nothing is closed.
func SecuredOrPlain(listener net.Listener, cert, key string) (net.Listener, error) {
	conf, err := securedConfig(cert, key)
	if err != nil {
		return nil, err
	}
	return &splitting{Listener: listener, conf: conf, ready: make(chan net.Conn), errs: make(chan error), done: make(chan struct{})}, nil
}

// peeked is a connection whose first bytes were read to see what it is, and are read again first.
type peeked struct {
	net.Conn
	first []byte
}

func (p *peeked) Read(b []byte) (int, error) {
	if len(p.first) > 0 {
		n := copy(b, p.first)
		p.first = p.first[n:]
		return n, nil
	}
	return p.Conn.Read(b)
}

// splitting is a listener whose connections are TLS or plain HTTP, each as its first byte says.
type splitting struct {
	net.Listener
	conf  *tls.Config
	ready chan net.Conn
	errs  chan error
	done  chan struct{}
	start sync.Once
	stop  sync.Once
}

func (l *splitting) run() {
	for {
		c, err := l.Listener.Accept()
		if err != nil {
			select {
			case l.errs <- err:
			case <-l.done:
				return
			}
			if errors.Is(err, net.ErrClosed) {
				return
			}
			continue
		}
		go l.sort(c)
	}
}

func (l *splitting) sort(c net.Conn) {
	first := make([]byte, 1)
	_ = c.SetReadDeadline(time.Now().Add(Patience))
	n, err := c.Read(first)
	_ = c.SetReadDeadline(time.Time{})
	if n == 0 || err != nil {
		_ = c.Close()
		return
	}
	var out net.Conn = &peeked{Conn: c, first: first[:n]}
	if first[0] == 0x16 { // (a TLS hello)
		out = tls.Server(out, l.conf)
	}
	select {
	case l.ready <- out:
	case <-l.done:
		_ = c.Close()
	}
}

func (l *splitting) Accept() (net.Conn, error) {
	l.start.Do(func() { go l.run() })
	select {
	case c := <-l.ready:
		return c, nil
	case err := <-l.errs:
		return nil, err
	case <-l.done:
		return nil, net.ErrClosed
	}
}

func (l *splitting) Close() error {
	l.stop.Do(func() { close(l.done) })
	return l.Listener.Close()
}

// HTTPS is whether a request came over HTTPS: on the app's own TLS, or, proxied (the connection is from a reverse
// proxy the app trusts, never anyone else), as the proxy says the browser's was (X-Forwarded-Proto: https).
func HTTPS(r *http.Request, proxied bool) bool {
	if r.TLS != nil {
		return true
	}
	return proxied && strings.EqualFold(strings.TrimSpace(strings.SplitN(r.Header.Get("X-Forwarded-Proto"), ",", 2)[0]), "https")
}

// CookieName is what a cookie is called: over HTTPS "__Host-" before its name, which a browser takes only with
// Secure, for the whole site, from this host alone.
func CookieName(name string, secure bool) string {
	if secure {
		return "__Host-" + name
	}
	return name
}

var (
	cookieNameRe  = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)
	cookieValueRe = regexp.MustCompile(`^[A-Za-z0-9._~+/=-]*$`)
)

// Cookie is a Set-Cookie's value: name (CookieName's) given value for maxAge seconds (0 takes it back), HttpOnly,
// SameSite=Strict, the whole site's; secure (HTTPS's answer): Secure, and never sent over plain HTTP. It panics for a
// name or value that isn't letters, digits and - _ . ~ + / = only.
func Cookie(name, value string, maxAge int, secure bool) string {
	if !cookieNameRe.MatchString(name) || !cookieValueRe.MatchString(value) {
		panic("secureheaders: a cookie's name and value: letters, digits and - _ . ~ + / = only")
	}
	out := CookieName(name, secure) + "=" + value + "; Path=/; Max-Age=" + strconv.Itoa(maxAge) + "; HttpOnly; SameSite=Strict"
	if secure {
		out += "; Secure"
	}
	return out
}
