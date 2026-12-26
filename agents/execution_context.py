from datetime import datetime, timezone
from uuid import uuid4


class ExecutionContext:
    """
    Lightweight in-memory context for one MediOrchestrate request.

    The context records:

    - what the orchestration workflow planned
    - which agents actually executed
    - what each agent found
    - outputs that can be consumed by later agents
    - whether human review is required
    - the final workflow status
    """

    def __init__(
        self,
        intent: str = None,
        subject_id: int = None,
    ):
        self.request_id = str(uuid4())
        self.created_at = datetime.now(
            timezone.utc
        ).isoformat()

        self.intent = intent
        self.subject_id = subject_id

        self.planned_agents = []
        self.executed_agents = []

        self.findings = []

        # Shared outputs between agents.
        self.agent_outputs = {}

        self.requires_human_review = False
        self.final_status = None

    def plan_agent(
        self,
        agent_name: str,
        purpose: str,
    ):
        self.planned_agents.append({
            "agent": agent_name,
            "purpose": purpose,
        })

    def record_agent(
        self,
        agent_name: str,
        status: str,
        purpose: str = None,
        requires_human_review: bool = False,
        summary: str = None,
    ):
        self.executed_agents.append({
            "agent": agent_name,
            "status": status,
            "purpose": purpose,
            "requires_human_review": (
                requires_human_review
            ),
            "summary": summary,
        })

        if requires_human_review:
            self.requires_human_review = True

    def add_finding(
        self,
        source_agent: str,
        finding_type: str,
        details,
    ):
        self.findings.append({
            "source_agent": source_agent,
            "finding_type": finding_type,
            "details": details,
        })

    def store_agent_output(
        self,
        agent_name: str,
        output,
    ):
        """
        Store an agent's output so later agents
        can consume it.
        """
        self.agent_outputs[agent_name] = output

    def get_agent_output(
        self,
        agent_name: str,
    ):
        """
        Retrieve a previously stored agent output.
        """
        return self.agent_outputs.get(
            agent_name
        )

    def set_final_status(
        self,
        status: str,
    ):
        self.final_status = status

    def to_dict(self) -> dict:
        return {
            "request_id": self.request_id,
            "created_at": self.created_at,
            "intent": self.intent,
            "subject_id": self.subject_id,
            "planned_agents": self.planned_agents,
            "executed_agents": self.executed_agents,
            "findings": self.findings,
            "agent_outputs": self.agent_outputs,
            "requires_human_review": (
                self.requires_human_review
            ),
            "final_status": self.final_status,
        }