// funcdump: list every top-level function/method of a Go source tree with a
// hash of its AST-normalised body (comments dropped, gofmt layout), so that
// func_history.py can tell semantic edits from cosmetic ones across snapshots.
//
//   go run funcdump.go <root> > funcs.jsonl
//
// One JSON object per line: {"file","pkg","recv","name","key","start","end","hash"}.
// key = "<dir>/<recv>.<name>" (dir relative to root, "." for root); a rename
// therefore shows up as delete+insert, never as an edit.
package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/printer"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

type rec struct {
	File  string `json:"file"`
	Pkg   string `json:"pkg"`
	Recv  string `json:"recv"`
	Name  string `json:"name"`
	Key   string `json:"key"`
	Start int    `json:"start"`
	End   int    `json:"end"`
	Hash  string `json:"hash"`
}

func recvName(fd *ast.FuncDecl) string {
	if fd.Recv == nil || len(fd.Recv.List) == 0 {
		return ""
	}
	var b bytes.Buffer
	printer.Fprint(&b, token.NewFileSet(), fd.Recv.List[0].Type)
	return strings.TrimPrefix(b.String(), "*")
}

func main() {
	root := os.Args[1]
	enc := json.NewEncoder(os.Stdout)
	filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			base := d.Name()
			if path != root && (strings.HasPrefix(base, ".") || base == "vendor" || base == "testdata" || base == "eval") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}
		fset := token.NewFileSet()
		// parser mode 0: comments are not attached, so the printer never emits them.
		f, err := parser.ParseFile(fset, path, nil, 0)
		rel, _ := filepath.Rel(root, path)
		if err != nil {
			fmt.Fprintf(os.Stderr, "skip %s: %v\n", path, err)
			enc.Encode(map[string]string{"parse_error": rel, "error": err.Error()})
			return nil
		}
		dir := filepath.Dir(rel)
		for _, decl := range f.Decls {
			fd, ok := decl.(*ast.FuncDecl)
			if !ok {
				continue
			}
			var b bytes.Buffer
			printer.Fprint(&b, fset, fd)
			sum := sha256.Sum256(b.Bytes())
			recv := recvName(fd)
			name := fd.Name.Name
			key := dir + "/" + name
			if recv != "" {
				key = dir + "/" + recv + "." + name
			}
			enc.Encode(rec{
				File: rel, Pkg: f.Name.Name, Recv: recv, Name: name, Key: key,
				Start: fset.Position(fd.Pos()).Line, End: fset.Position(fd.End()).Line,
				Hash: hex.EncodeToString(sum[:]),
			})
		}
		return nil
	})
}
