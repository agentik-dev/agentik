"""The records holder is looked up under the environment a verb was given (P0-4)."""

import io
import os
import shutil
import tempfile
import unittest
from unittest import mock

import agentik_records
from spec import intake


class RecordsLookupEnvironment(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_intake_resolves_the_holder_under_the_given_environment(self):
        seen = []

        def resolve(start, *, env=None):
            seen.append(env)
            raise agentik_records.NoRepo(start)

        path = os.path.join(self.tmp, "requirements.md")
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("# Requirements\n")
        given = dict(os.environ, HOME=os.path.join(self.tmp, "home"), GIT_DIR=self.tmp)
        err = io.StringIO()
        with mock.patch.object(agentik_records, "resolve", side_effect=resolve):
            code = intake.main([path], io.StringIO(), err, env=given)
        self.assertEqual(code, 2, err.getvalue())
        self.assertEqual(len(seen), 1, err.getvalue())
        self.assertIsNotNone(seen[0], "the lookup ran under the process environment")
        self.assertEqual(seen[0].get("HOME"), given["HOME"])
        self.assertEqual(seen[0].get("GIT_DIR"), self.tmp)


if __name__ == "__main__":
    unittest.main()
