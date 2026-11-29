// Package checks holds the individual checks run by "creator doctor".
//
// To add a check:
//
//  1. Create one new file in this folder, for example git.go.
//
//  2. Define a type that implements framework.Check (ID, Title, Order, Run).
//     Run only looks; it must never change anything on the computer.
//
//  3. Register it from init():
//
//     func init() { framework.Register(gitCheck{}) }
//
// Checks that talk to PathCreators with the builder's sign-in use session.go: loadSession
// for the saved sign-in, gatewayAddress for the gateway the server vouches for (the token is
// never sent to an address read from a settings file), and networkTimeout to bound each
// call. A check that doesn't apply yet (the server doesn't offer it) returns framework.Skip.
//
// Rules:
//
//   - ID is short, lower case, and uses dashes: "git".
//   - Title is a short label: "Git".
//   - Message says what was found in plain words. When the status is Warn or
//     Fail, Fix says exactly what to do next, for someone who has never used
//     a terminal.
//   - Order leaves gaps (10, 20, 30, ...) so checks can be added in between.
//   - Make anything the check reads from the real computer (OS, home
//     directory, PATH) a field, so tests can use fake values.
//
// main.go imports this package for its side effects, so a new file is all
// that is needed. The test in this package checks every registered check.
package checks
