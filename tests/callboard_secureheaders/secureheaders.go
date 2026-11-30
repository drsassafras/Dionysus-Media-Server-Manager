// Package secureheaders is what every response of every server of mine sends, built in one place, and the standard
// it's held to, checked in one place (a shared library from MyStandards: secureheaders; secureheaders.py is its twin, and
// says the standard in full). The strictest a browser takes: a Content-Security-Policy that starts from default-src 'none'
// and names only the server's own files, nonces and hashes, with Trusted Types; other sites' windows and files kept apart
// (Cross-Origin-Opener-Policy, -Embedder-Policy, -Resource-Policy); every browser feature off (Permissions-Policy) but the
// ones the app uses; nosniff, never framed, no referrer, never a shared cache.
//
//	Headers(o)      the headers of one response, as name and value pairs (a panic for a value the standard doesn't
//	                take, so a loose one is never sent: Build says it as an error instead)
//	CSP(o)          its Content-Security-Policy alone
//	Problems(h)     what a response's headers get wrong, each with its check: none, held to the standard
//
// Both libraries are held to cases.json. A copy of the template, kept in step with it: never edit it here.
package secureheaders

import (
	"fmt"
	"net/http"
	"regexp"
	"strings"
)

// Version is the library's.
const Version = 1

// Features is every feature a page could ask the browser for (Permissions-Policy), each off unless the app says it uses it.
var Features = []string{"accelerometer", "autoplay", "bluetooth", "camera", "clipboard-read", "clipboard-write", "display-capture",
	"encrypted-media", "fullscreen", "gamepad", "geolocation", "gyroscope", "hid", "idle-detection", "local-fonts",
	"magnetometer", "microphone", "midi", "payment", "picture-in-picture", "publickey-credentials-create",
	"publickey-credentials-get", "screen-wake-lock", "serial", "usb", "web-share", "window-management",
	"xr-spatial-tracking"}

// Checks is the standard's checks, by the names the page checks know them by (MyStandards' templates/pagechecks).
var Checks = []string{"headers_basic", "csp_strict", "trusted_types", "isolation", "permissions_policy"}

var (
	basic = [][2]string{{"X-Content-Type-Options", "nosniff"}, {"X-Frame-Options", "DENY"}, {"Referrer-Policy", "no-referrer"},
		{"Cross-Origin-Resource-Policy", "same-origin"}, {"X-Permitted-Cross-Domain-Policies", "none"}, {"Origin-Agent-Cluster", "?1"}}
	isolation = [][2]string{{"Cross-Origin-Opener-Policy", "same-origin"}, {"Cross-Origin-Embedder-Policy", "require-corp"}}
	cacheOK   = []string{"no-store", "no-cache", "private"} // (one of these in every Cache-Control)
	fetch     = []string{"script-src", "style-src", "img-src", "font-src", "connect-src", "media-src", "manifest-src", "worker-src"}
	nonceRe   = regexp.MustCompile(`^'nonce-[A-Za-z0-9+/_-]{16,}={0,2}'$`)
	hashRe    = regexp.MustCompile(`^'sha(256|384|512)-[A-Za-z0-9+/_-]{43,}={0,2}'$`)
	policyRe  = regexp.MustCompile(`^[A-Za-z0-9#=_/@.%-]+$`)
	splitRe   = regexp.MustCompile(`[,\s]+`)
)

// Options is what one response says of itself: Nonce, this response's, for its own script and style tags; each of
// the rest the sources that kind of thing may come from ('self', a hash; data: for pictures and fonts), none where it
// isn't said. Form: where a form may be sent ('none', the default, or 'self'). Policies: the Trusted Types policies the
// page's scripts make (none: no script may hand HTML to the page at all). Cache: its Cache-Control (no-store unless
// said; no-cache or private with it otherwise). Allow: the browser features the app uses (Permissions-Policy).
type Options struct {
	Nonce                                                      string
	Script, Style, Img, Font, Connect, Media, Manifest, Worker []string
	Form                                                       string
	Policies                                                   []string
	Cache                                                      string
	Allow                                                      []string
}

// Problem is one thing a response's headers get wrong: the check it fails, and what.
type Problem struct{ Check, What string }

func scripted(directive string) bool { return directive == "script-src" || directive == "style-src" }
func dataToo(directive string) bool  { return directive == "img-src" || directive == "font-src" }

// source is whether a directive may name this source.
func source(directive, token string) bool {
	if token == "'self'" {
		return true
	}
	if scripted(directive) && (nonceRe.MatchString(token) || hashRe.MatchString(token)) {
		return true
	}
	return dataToo(directive) && token == "data:"
}

func takes(directive string) string {
	out := "'self'"
	if scripted(directive) {
		out += ", a nonce or a hash"
	}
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
	parts = append(parts, "base-uri 'none'", "form-action "+form, "frame-ancestors 'none'", "require-trusted-types-for 'script'", "trusted-types "+trusted)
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
	return append(out, [2]string{"Permissions-Policy", features}, [2]string{"Cache-Control", cache}), nil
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

// Problems is what a response's headers get wrong by the standard; none where they hold to it. A header sent twice is
// taken as the browser takes it: its values joined (a second Content-Security-Policy could only tighten the first, but
// says the server sends headers from two places: said).
func Problems(h http.Header) []Problem {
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
		out = append(out, Problem{"csp_strict", "Content-Security-Policy: not sent"}, Problem{"trusted_types", "Content-Security-Policy: not sent"})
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
			case "default-src", "base-uri", "frame-ancestors", "form-action", "require-trusted-types-for", "trusted-types":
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
