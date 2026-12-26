from reviewer.diff_parser import parse_diff

SIMPLE = """diff --git a/app/x.py b/app/x.py
index 111..222 100644
--- a/app/x.py
+++ b/app/x.py
@@ -1,4 +1,5 @@
 import os
-import sys
+import sys, json
+import re
 
 def f():
@@ -10,2 +11,3 @@ def g():
     a = 1
+    b = 2
     return a
diff --git a/new.txt b/new.txt
new file mode 100644
index 0000000..333
--- /dev/null
+++ b/new.txt
@@ -0,0 +1,2 @@
+hello
+world
\\ No newline at end of file
diff --git a/old.txt b/old.txt
deleted file mode 100644
--- a/old.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
diff --git a/img.png b/img.png
Binary files a/img.png and b/img.png differ
"""


def test_parses_files_and_flags():
    files = parse_diff(SIMPLE)
    assert [f.path for f in files] == ["app/x.py", "new.txt", "old.txt", "img.png"]
    x, new, old, img = files
    assert len(x.hunks) == 2
    assert new.is_new and old.is_deleted and img.is_binary
    assert old.path == "old.txt"


def test_line_numbers_follow_new_file():
    x = parse_diff(SIMPLE)[0]
    assert x.added_lines() == {2, 3, 12}
    assert x.commentable_lines() == {1, 2, 3, 4, 5, 11, 12, 13}
    assert x.additions == 3 and x.deletions == 1


def test_no_newline_marker_is_ignored():
    new = parse_diff(SIMPLE)[1]
    assert new.added_lines() == {1, 2}


def test_numbered_render_shows_new_line_numbers():
    text = parse_diff(SIMPLE)[0].render()
    assert "### File: app/x.py" in text
    assert "    3 + import re" in text
    assert "      - import sys" in text  # removed lines carry no new number


def test_rename():
    diff = """diff --git a/a.py b/b.py
similarity index 90%
rename from a.py
rename to b.py
--- a/a.py
+++ b/b.py
@@ -1,1 +1,1 @@
-x = 1
+x = 2
"""
    (f,) = parse_diff(diff)
    assert f.is_rename and f.path == "b.py" and f.old_path == "a.py"
    assert "(renamed from a.py)" in f.render()


def test_real_example(push1_diff):
    files = parse_diff(push1_diff)
    paths = {f.path for f in files}
    assert {"app/auth.py", "app/validators.py", "app/rate_limit.py"} <= paths
    auth = next(f for f in files if f.path == "app/auth.py")
    assert auth.is_new and 18 in auth.added_lines()
