// Package registry is a small, ordered, duplicate-safe list of named items.
//
// Setup steps and doctor checks both use it. Items register themselves from
// init() functions, so a mistake (an empty or repeated ID) is a programming
// error and panics at start-up, where a test will catch it.
package registry

import (
	"cmp"
	"fmt"
	"slices"
	"sync"
)

// Item is anything with a stable ID and a sort position.
type Item interface {
	ID() string
	Order() int
}

// Registry holds items of one kind. The zero value is not usable; call New.
type Registry[T Item] struct {
	kind  string
	mu    sync.Mutex
	items map[string]T
}

// New returns an empty registry. kind names the items in panic messages,
// for example "setup step".
func New[T Item](kind string) *Registry[T] {
	return &Registry[T]{kind: kind, items: make(map[string]T)}
}

// Register adds item. It panics if item is nil, its ID is empty, or another
// item already uses the same ID.
func (r *Registry[T]) Register(item T) {
	if any(item) == nil {
		panic(fmt.Sprintf("%s: Register called with nil", r.kind))
	}
	id := item.ID()
	if id == "" {
		panic(fmt.Sprintf("%s: Register called with an empty ID (%T)", r.kind, item))
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if prev, ok := r.items[id]; ok {
		panic(fmt.Sprintf("%s: duplicate ID %q (%T and %T)", r.kind, id, prev, item))
	}
	r.items[id] = item
}

// All returns every item, sorted by Order and then by ID.
func (r *Registry[T]) All() []T {
	r.mu.Lock()
	out := make([]T, 0, len(r.items))
	for _, it := range r.items {
		out = append(out, it)
	}
	r.mu.Unlock()
	slices.SortFunc(out, func(a, b T) int {
		return cmp.Or(cmp.Compare(a.Order(), b.Order()), cmp.Compare(a.ID(), b.ID()))
	})
	return out
}
