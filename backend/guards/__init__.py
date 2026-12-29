"""Only an explicit UI command in the server-owned document can mutate it."""

from fastapi import HTTPException

from backend.observability import event


def authorize(user, document, command):
    if (
        command.document != (document["id"] if document else None)
        or (document and document["student_id"] != user["id"])
        or command.action == "cloud"
    ):
        event("guard")
        raise HTTPException(403, "Доступ запрещён.")


def inference(mode, path, kind):
    allowed = {
        "JobAccepted": "card-generation-jobs",
        "AnswerEvaluation": "answers/evaluate",
    }
    if mode != "local" or not (
        (kind in allowed and path == allowed[kind])
        or (
            kind == "GenerationJob"
            and path.startswith("card-generation-jobs/")
            and len(path) == len("card-generation-jobs/") + 36
            and all(c in "0123456789abcdef-" for c in path.split("/", 1)[1])
        )
    ):
        event("guard")
        raise ValueError("AI route denied")
