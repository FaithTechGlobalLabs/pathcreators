package cmd

// Secret redaction for "creator doctor --send" (E11.S2, INS-10). The same rules as the server
// (backend/src/pathcreators/help/redaction.py); both pass testdata/secret_vectors.json. Go's
// regexp has no look-behind, so "not after a letter or digit" is a captured prefix that is put
// back.

import (
	"regexp"
	"strings"
)

const removed = "[removed]"

// notAfterAlnum is the prefix every shape needs: the start, or a character that isn't a letter
// or digit ("creds_pcb_..." still counts).
const notAfterAlnum = `(^|[^A-Za-z0-9])`

// secretShapes are secrets wherever they appear, anchored on a vendor prefix or a structure.
var secretShapes = func() []*regexp.Regexp {
	shapes := []string{
		`pcb_[A-Za-z0-9_\-]{16,}`,                                     // PathCreators builder tokens
		`sk-[A-Za-z0-9_\-]{16,}`,                                      // Anthropic sk-ant-, OpenAI-style sk-
		`(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}`,                    // Stripe
		`do[opr]_v1_[A-Za-z0-9]{20,}`,                                 // DigitalOcean
		`glpat-[A-Za-z0-9_\-]{20,}`,                                   // GitLab
		`AIza[0-9A-Za-z_\-]{35}`,                                      // Google API keys
		`(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})`, // GitHub
		`hf_[A-Za-z0-9]{30,}`,                                         // Hugging Face
		`npm_[A-Za-z0-9]{30,}`,                                        // npm
		`(?:AKIA|ASIA)[0-9A-Z]{16,}`,                                  // AWS access key ids
		`xox[aboprs]-[A-Za-z0-9\-]{10,}`,                              // Slack tokens
		`https://hooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_\-]+`, // Slack webhooks
		`eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]*`,              // JWTs, signed or not
		`(?i:bearer|basic)\s+[A-Za-z0-9._~+/\-]{12,}=*`,                              // HTTP credentials
	}
	out := make([]*regexp.Regexp, len(shapes))
	for i, s := range shapes {
		out[i] = regexp.MustCompile(notAfterAlnum + s)
	}
	return out
}()

// privateKeyBlock is a PEM or PGP private key, whole or cut off.
var privateKeyBlock = regexp.MustCompile(`(?s)-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)`)

// urlUserinfo is everything between "://" and the last "@" of an address; it is removed when it
// holds a "user:password" colon, whatever the password's characters.
var urlUserinfo = regexp.MustCompile(`://(\S*)@`)

// assignment is key=value, key: value, "key": "value" or key='value' where a word of the key
// names a secret. Only the value goes, at any length.
var assignment = regexp.MustCompile(`(?i)(^|[^A-Za-z0-9_\-.])` +
	`((?:[A-Za-z0-9]+[_\-.])*(?:password|passwd|pass|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|private[_\-]?key|credentials?|client[_\-]secret)(?:[_\-.][A-Za-z0-9]+)*)` +
	`(["']?\s*[:=]\s*)` +
	`(?:"([^"]*)"|'([^']*)'|([^\s"',;&]+))`)

// replaceSubmatches calls fn with each match's groups (index 0 is the whole match, "" for a
// group that didn't take part, ok[i] says whether it did) and puts back what fn returns.
func replaceSubmatches(re *regexp.Regexp, s string, fn func(groups []string, ok []bool) string) string {
	var b strings.Builder
	last := 0
	for _, m := range re.FindAllStringSubmatchIndex(s, -1) {
		groups := make([]string, len(m)/2)
		ok := make([]bool, len(m)/2)
		for i := range groups {
			if m[2*i] >= 0 {
				groups[i], ok[i] = s[m[2*i]:m[2*i+1]], true
			}
		}
		b.WriteString(s[last:m[0]])
		b.WriteString(fn(groups, ok))
		last = m[1]
	}
	b.WriteString(s[last:])
	return b.String()
}

// scrubSecrets replaces literals (known secrets, such as this computer's builder token) and
// anything shaped like a secret with "[removed]".
func scrubSecrets(s string, literals ...string) string {
	for _, l := range literals {
		if l != "" {
			s = strings.ReplaceAll(s, l, removed)
		}
	}
	for _, re := range secretShapes {
		s = re.ReplaceAllString(s, "${1}"+removed)
	}
	s = privateKeyBlock.ReplaceAllString(s, removed)
	s = replaceSubmatches(urlUserinfo, s, func(g []string, _ []bool) string {
		if !strings.Contains(g[1], ":") || g[1] == removed {
			return g[0]
		}
		return "://" + removed + "@"
	})
	return replaceSubmatches(assignment, s, func(g []string, ok []bool) string {
		value, quote := g[6], ""
		switch {
		case ok[4]:
			value, quote = g[4], `"`
		case ok[5]:
			value, quote = g[5], "'"
		}
		if value == "" || value == removed {
			return g[0]
		}
		return g[1] + g[2] + g[3] + quote + removed + quote
	})
}
