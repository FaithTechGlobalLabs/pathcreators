// Package release holds Creator's release tooling: the install scripts
// (install.sh, install.ps1) and the local release build (build-local.sh). Its
// tests run both install scripts against a local, signed release: install.sh
// in the POSIX shells on this machine, install.ps1 in a PowerShell container.
// See README.md.
package release
