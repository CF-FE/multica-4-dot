"""Isolated original-card, Run and mailbox responses shared by T5 tests."""
from copy import deepcopy
import json
from uuid import NAMESPACE_URL, UUID, uuid5

from t5_handoff.managed import COMPLETED
from t5_handoff.observe import digest

ACTION = "t5-receipt-check"
VERSION = "v1"


def uid(n):
    return str(UUID(int=n))


JOB = "t5-isolated-receipt-check"
APPROVAL = "t5-isolated-approval"
PROJECT, ISSUE, WORKSPACE, PARENT, LEAD, APPROVER, AUTHOR, COMMENT, SIGNATURE, RUN = [uid(n) for n in range(1, 11)]


class Routes:
    project, approver, author, principal, mailbox_subject = PROJECT, APPROVER, AUTHOR, "github:42", "42"

    def __init__(self):
        self.target = dict(instance_id="tencent", workspace_id=WORKSPACE, project_id=PROJECT, issue_id=ISSUE,
                           thread_id=PARENT, parent_id=PARENT, target_type="agent", target_id=LEAD)
        self.payload = dict(schema_version=1, sender="mac-work", recipient="cloud-dot", target=self.target,
                            origin_task_id=ISSUE, report_route="task-mailbox:original-job", request_id=APPROVAL,
                            scope="核验一次签收", action=ACTION, version=VERSION, endpoint="accepted",
                            issue_ref=f"https://multica.invalid/space/issues/{ISSUE}#comment-{PARENT}")
        self.record = dict(**{k: self.target[k] for k in ("instance_id", "workspace_id", "project_id",
                                                          "issue_id", "thread_id", "parent_id")},
                           lead_type="agent", lead_id=LEAD, identifier="CLOU-158", complete=True,
                           opened_by="multica-agent-" + LEAD, scope=self.payload["scope"],
                           issue_ref=self.payload["issue_ref"], request_id=APPROVAL,
                           approver_id=APPROVER, reply_ref="chatgpt:original-reference",
                           attested_by="g8-private-approval", attested_at="2026-12-09T03:42:00+00:00",
                           status="approved", decision="approved")
        self.comments = [dict(id=PARENT, issue_id=ISSUE, parent_id=None, author_type="member", author_id=APPROVER,
                              type="comment", deleted_at=None,
                              content=self.payload["scope"] + f"\n原信箱 job_id={JOB}，原请示 request_id={APPROVAL}。")]
        self.native_requests = []
        self.mailbox_reports = []
        self.results = []
        self.history = []
        self.claim = False
        self.cancelled = False
        self.sent = None
        self.delivery_available = True
        self.lose_native_ack = self.lose_mail_ack = self.lose_before_send = False

    def job(self, job_id):
        return dict(job_id=job_id, payload=deepcopy(self.payload), payload_hash=digest(self.payload),
                    status=COMPLETED if self.results else "PERSISTED",
                    cancel_requested=self.cancelled, latest_result_version=len(self.results))

    def mail(self, operation, job_id):
        assert operation == "job"
        return {"job": self.job(job_id), "results": deepcopy(self.results)}

    def approval(self, request):
        assert request == APPROVAL
        return {**deepcopy(self.record), "comments": deepcopy(self.comments)}

    def delivery(self, approval):
        if not self.delivery_available:
            raise RuntimeError("journal disposition unavailable")
        if self.sent:
            return dict(author_id=AUTHOR, comment_id=COMMENT, handoff_id=self.sent["request_id"])
        return None

    def claimed(self, args):
        return self.claim and self.sent == args

    def runs(self, approval):
        assert approval["signature_id"] == SIGNATURE
        return self.history

    def sign(self):
        self.comments.append(dict(id=SIGNATURE, issue_id=ISSUE, parent_id=COMMENT, author_type="agent",
                                  author_id=LEAD, type="comment", deleted_at=None,
                                  created_at="2026-12-09T03:44:00Z",
                                  content="audit-handoff-accepted " + json.dumps(dict(
                                      handoff_id=self.sent["request_id"], action=ACTION,
                                      version=VERSION, next_step="核对签收"))))
        self.history = [dict(id=RUN, issue_id=ISSUE, workspace_id=WORKSPACE, project_id=PROJECT,
                             agent_id=LEAD, trigger_comment_id=COMMENT, status="completed",
                             started_at="2026-12-09T03:43:55Z", completed_at="2026-12-09T03:44:05Z")]

    def call(self, service, name, args):
        if service == "multica-backend":
            assert name == "reply_issue_thread"
            self.native_requests.append(deepcopy(args))
            if self.lose_before_send:
                raise TimeoutError
            self.sent, self.claim = deepcopy(args), True
            handoff = args["request_id"]
            key = uuid5(NAMESPACE_URL, f"multica-audit:tencent:{WORKSPACE}:{self.principal}:{handoff}")
            body = f"[@审计接手人](mention://agent/{LEAD})\n`audit-handoff:{handoff}:{key}`\n\n{args['content']}"
            self.comments.append(dict(id=COMMENT, issue_id=ISSUE, parent_id=PARENT, author_id=AUTHOR,
                                      author_type="member", type="comment", deleted_at=None,
                                      content=body, created_at="2026-12-09T03:43:52Z"))
            if self.lose_native_ack:
                raise TimeoutError
            return {**{k: args[k] for k in ("instance_id", "workspace_id", "project_id", "issue_id", "request_id")},
                    "status": "confirmed",
                    "receipt": dict(comment_id=COMMENT, author_id=AUTHOR, author_type="member", target_id=LEAD,
                                    target_type="agent", parent_id=PARENT, thread_id=PARENT)}
        assert service == "mailbox"
        if name == "whoami":
            return dict(service="task-mailbox", subject=self.mailbox_subject)
        if name == "get_job":
            return self.job(args["job_id"])
        if name == "publish_result":
            self.mailbox_reports.append(deepcopy(args))
            if not self.results:
                self.results.append({**deepcopy(args), "version": 1, "result_hash": digest(args["result"])})
            if self.lose_mail_ack:
                raise TimeoutError
            return deepcopy(self.results[0])
        assert name == "get_result" and args["job_id"] == JOB and args["version"] == 1
        return deepcopy(self.results[0])
