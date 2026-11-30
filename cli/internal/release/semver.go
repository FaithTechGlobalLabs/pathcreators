package release

import (
	"strconv"
	"strings"
)

// Compare orders two versions like semantic versions ("1.2.3", "v1.2.3-rc.1", build metadata
// after "+" ignored): -1 when a is older, 0 when equal, 1 when newer. ok is false when either
// isn't a version (a git hash, say): then nothing can be called a downgrade.
func Compare(a, b string) (order int, ok bool) {
	pa, oka := parseVersion(a)
	pb, okb := parseVersion(b)
	if !oka || !okb {
		return 0, false
	}
	for i := range 3 {
		if pa.nums[i] != pb.nums[i] {
			return signOf(pa.nums[i] - pb.nums[i]), true
		}
	}
	switch {
	case pa.pre == pb.pre:
		return 0, true
	case pa.pre == "": // a release is newer than its pre-releases
		return 1, true
	case pb.pre == "":
		return -1, true
	}
	return comparePre(pa.pre, pb.pre), true
}

// Valid reports whether v is a version Compare can order ("1.2.3", "v1.2.3-rc.1").
func Valid(v string) bool {
	_, ok := parseVersion(v)
	return ok
}

// Older reports whether target is older than current (false when either isn't a version).
func Older(target, current string) bool {
	order, ok := Compare(target, current)
	return ok && order < 0
}

type parsed struct {
	nums [3]int
	pre  string
}

func parseVersion(v string) (parsed, bool) {
	v = strings.TrimPrefix(strings.TrimSpace(v), "v")
	if i := strings.IndexByte(v, '+'); i >= 0 {
		v = v[:i]
	}
	var p parsed
	core := v
	if i := strings.IndexByte(v, '-'); i >= 0 {
		core, p.pre = v[:i], v[i+1:]
	}
	parts := strings.Split(core, ".")
	if len(parts) != 3 {
		return p, false
	}
	for i, s := range parts {
		n, err := strconv.Atoi(s)
		if err != nil || n < 0 {
			return p, false
		}
		p.nums[i] = n
	}
	return p, true
}

func comparePre(a, b string) int {
	as, bs := strings.Split(a, "."), strings.Split(b, ".")
	for i := 0; i < len(as) && i < len(bs); i++ {
		na, ea := strconv.Atoi(as[i])
		nb, eb := strconv.Atoi(bs[i])
		switch {
		case ea == nil && eb == nil && na != nb:
			return signOf(na - nb)
		case ea == nil && eb != nil:
			return -1
		case ea != nil && eb == nil:
			return 1
		case as[i] != bs[i]:
			return strings.Compare(as[i], bs[i])
		}
	}
	return signOf(len(as) - len(bs))
}

func signOf(n int) int {
	switch {
	case n < 0:
		return -1
	case n > 0:
		return 1
	}
	return 0
}
