package steps

import (
	"path/filepath"
	"strings"
)

// TeamRepoFolders are the folders where the team-repo step (E07.S3) keeps the clone of the
// team repository, best first: the builder's choice ("creator repo folder"), setup's record,
// then the default ~/PathCreators/<name>. Only local files are read, so "creator" can find the
// clone in milliseconds before it starts Claude Code there (E06.S6, CRT-01). The caller checks
// that a folder is really a clone of fullName.
func TeamRepoFolders(fullName, name string) []string {
	m, err := thisMachine()
	if err != nil {
		return nil
	}
	var out []string
	if override, err := folderOverride(m.creatorDir); err == nil && override != "" {
		out = append(out, override)
	}
	var rec repoRecord
	if found, _ := loadRecord(m.creatorDir, repoStepID, &rec); found && rec.Path != "" && strings.EqualFold(rec.FullName, fullName) {
		out = append(out, rec.Path)
	}
	if isSafeName(name) {
		out = append(out, DefaultRepoFolder(m.home, name), filepath.Join(m.home, name))
	}
	return out
}
