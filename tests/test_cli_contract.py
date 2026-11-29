"""Check meaning of a successful public invocation, not just process exit status."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from tests.test_public_memory import cli


class CliProtocol(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_compare_carries_verified_same_source_and_decision_points(self):
        p=cli("compare","--root",str(self.root/"compare"),"--seed","7","--deadline-ms","1000")
        self.assertEqual(0,p.returncode,p.stderr)
        pair = json.loads(p.stdout)
        self.assertEqual("robot-memory.pair.v1",pair["schema"])
        self.assertTrue(pair["matched_input"])
        self.assertEqual({"task_only", "always_on"},set(pair["arms"]))
        traces=[]
        for arm in ("task_only", "always_on"):
            a=pair["arms"][arm]
            self.assertEqual(10,a["captured_samples"])
            self.assertEqual(0 if arm=="task_only" else 10,a["writer_samples"])
            tr=json.loads((self.root/"compare"/arm/"trace.json").read_text())
            traces.append(tr)
            serial=json.dumps(tr,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
            self.assertEqual(hashlib.sha256(serial).hexdigest(),a["manifest_sha256"])
            self.assertEqual(pair["manifest_sha256"], a["manifest_sha256"])
            self.assertEqual(["pick-7:3","pick-7:4","pick-7:5"],a["slip_window"]["ids"])
            # Compute truth independently from records, not just the CLI's correct flag.
            by_seq={x["seq"]:x for x in tr["samples"]}
            truth=((6,"last_outcome","slip","pick-7:5"),
                   (10,"last_location",by_seq[8]["payload"]["location"],"pick-7:8"))
            self.assertEqual(2,len(a["queries"]))
            for query,(prefix,predicate,val,source) in zip(a["queries"],truth):
                q,ans = query["query"],query["answer"]
                self.assertEqual((prefix,predicate,1000),(q["through_seq"],q["predicate"],q["deadline_ms"]))
                self.assertEqual(("ok",val,[source]),(ans["status"],ans["value"],ans["evidence"]))
                self.assertLessEqual(query["elapsed_ms"], 1000)
                self.assertTrue(query["correct"])
            self.assertEqual("retry_carefully",a["queries"][0]["policy_action"])
        self.assertEqual(traces[0],traces[1])
        self.assertEqual([q["query"] for q in pair["arms"]["task_only"]["queries"]],
                         [q["query"] for q in pair["arms"]["always_on"]["queries"]])

    def test_recorded_trace_replays_but_a_modified_fixture_is_rejected(self):
        source=self.root/"demo"
        p=cli("demo","--root",str(source),"--seed","11")
        self.assertEqual(0,p.returncode,p.stderr)
        r=cli("replay","--root",str(self.root/"copy"),"--trace",str(source/"trace.json"))
        self.assertEqual(0,r.returncode,r.stderr)
        self.assertEqual(json.loads(p.stdout)["manifest_sha256"],json.loads(r.stdout)["manifest_sha256"])
        tampered = json.loads((source/"trace.json").read_text())
        tampered["samples"][0]["seq"]=1234
        f=self.root/"tampered.json"; f.write_text(json.dumps(tampered))
        bad=cli("replay","--root",str(self.root/"bad"),"--trace",str(f))
        self.assertNotEqual(0,bad.returncode)
        self.assertIn("unchanged", bad.stderr)

    def test_unmatched_algorithms_cannot_be_reported_as_paired(self):
        f=self.root/"config.json"
        f.write_text(json.dumps({"schema":"robot-memory.config.v1", "writer":"off"}))
        p=cli("compare","--root",str(self.root/"out"),"--config",str(f))
        self.assertNotEqual(0,p.returncode,p.stdout)
        self.assertIn("pair",p.stderr.lower())
        self.assertFalse((self.root/"out"/"comparison.json").is_file())

    def test_policy_fallback_changes_only_an_explicit_authored_toy_transition(self):
        for deadline,action,state in ((1000,"retry_carefully","held"),(0,"observe","awaiting_observation")):
            p=cli("simulate","--root",str(self.root/f"d{deadline}"),"--seed","1",
                  "--deadline-ms",str(deadline))
            self.assertEqual(0,p.returncode,p.stderr)
            result=json.loads(p.stdout)
            self.assertEqual("robot-memory.toy-loop.v1",result["schema"])
            self.assertEqual(("slipped",action,state),(result["steps"][0]["state"],
                result["steps"][0]["policy_action"],result["steps"][1]["state"]))
