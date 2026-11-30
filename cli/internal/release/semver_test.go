package release

import "testing"

func TestValidNamesOnlyReleaseNumbers(t *testing.T) {
	for v, want := range map[string]bool{
		"1.2.3": true, "v1.2.3": true, "1.2.3-rc.1": true, "1.2.3+build.5": true, "0.0.0-dev": true,
		"": false, "dev": false, "abc1234": false, "1.2": false, "1.2.x": false, "-1.2.3": false,
	} {
		if got := Valid(v); got != want {
			t.Errorf("Valid(%q) = %v, want %v", v, got, want)
		}
	}
}
