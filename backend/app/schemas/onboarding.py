from pydantic import BaseModel


class OnboardingStep(BaseModel):
    key: str
    title: str
    hint: str
    # Front-end route that takes the user to where the step is done.
    path: str
    done: bool


class OnboardingChecklist(BaseModel):
    role: str
    steps: list[OnboardingStep]
    completed: int
    total: int
    is_complete: bool
