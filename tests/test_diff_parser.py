import unittest
from app.services.diff_parser import DiffParser

SAMPLE_DIFF = """diff --git a/app/routes/user.py b/app/routes/user.py
new file mode 100644
index 0000000..8b13789
--- /dev/null
+++ b/app/routes/user.py
@@ -0,0 +1,4 @@
+def test_func():
+    x = 1
+    y = 2
+    return x + y
diff --git a/package-lock.json b/package-lock.json
index 1111111..2222222 100644
--- a/package-lock.json
+++ b/package-lock.json
@@ -1,1 +1,1 @@
-{"name": "old"}
+{"name": "new"}
"""


class TestDiffParser(unittest.TestCase):

    def test_file_filtering(self):
        # package-lock.json must be ignored
        self.assertTrue(DiffParser.should_ignore_file("package-lock.json"))
        self.assertTrue(DiffParser.should_ignore_file("dist/bundle.js"))
        self.assertTrue(DiffParser.should_ignore_file("assets/image.png"))
        self.assertFalse(DiffParser.should_ignore_file("src/main.py"))
        self.assertFalse(DiffParser.should_ignore_file("app/routes/user.py"))

    def test_diff_parsing(self):
        files = DiffParser.parse_diff(SAMPLE_DIFF)
        # Should only parse user.py, skipping package-lock.json
        self.assertEqual(len(files), 1)
        user_file = files[0]
        self.assertEqual(user_file.path, "app/routes/user.py")
        self.assertTrue(user_file.is_added)
        self.assertTrue(user_file.is_line_in_diff(3))

    def test_closest_diff_line(self):
        files = DiffParser.parse_diff(SAMPLE_DIFF)
        user_file = files[0]
        # Line 50 does not exist, closest should snap to max line in hunk (around 4)
        closest = user_file.get_closest_diff_line(50)
        self.assertTrue(user_file.is_line_in_diff(closest))


if __name__ == "__main__":
    unittest.main()
