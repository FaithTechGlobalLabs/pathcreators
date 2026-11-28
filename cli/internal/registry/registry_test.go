package registry

import (
	"strings"
	"testing"
)

type item struct {
	id    string
	order int
}

func (i item) ID() string { return i.id }
func (i item) Order() int { return i.order }

type named interface{ Item }

func TestAllSortsByOrderThenID(t *testing.T) {
	r := New[named]("thing")
	r.Register(item{"c", 20})
	r.Register(item{"b", 10})
	r.Register(item{"a", 20})
	r.Register(item{"z", 5})

	var got []string
	for _, it := range r.All() {
		got = append(got, it.ID())
	}
	if want := "z,b,a,c"; strings.Join(got, ",") != want {
		t.Fatalf("All() order = %v, want %s", got, want)
	}
}

func TestAllReturnsCopy(t *testing.T) {
	r := New[named]("thing")
	r.Register(item{"a", 1})
	first := r.All()
	first[0] = item{"changed", 0}
	if r.All()[0].ID() != "a" {
		t.Fatal("changing the slice from All() changed the registry")
	}
}

func TestRegisterPanics(t *testing.T) {
	cases := map[string]struct {
		setup func(r *Registry[named])
		add   named
		want  string
	}{
		"empty id":  {func(*Registry[named]) {}, item{"", 1}, "empty ID"},
		"nil":       {func(*Registry[named]) {}, nil, "nil"},
		"duplicate": {func(r *Registry[named]) { r.Register(item{"x", 1}) }, item{"x", 2}, `duplicate ID "x"`},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			r := New[named]("thing")
			tc.setup(r)
			defer func() {
				p := recover()
				if p == nil {
					t.Fatal("Register did not panic")
				}
				if msg, _ := p.(string); !strings.Contains(msg, tc.want) || !strings.HasPrefix(msg, "thing:") {
					t.Fatalf("panic = %v, want it to mention %q", p, tc.want)
				}
			}()
			r.Register(tc.add)
		})
	}
}
