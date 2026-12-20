from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_validator


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
AnswerIndices = Annotated[list[StrictInt], Field(min_length=1, max_length=6)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectCreate(Input):
    name: ShortText
    goal: str = Field("", max_length=1000)
    description: str = Field("", max_length=4000)


class ProjectUpdate(Input):
    name: ShortText | None = None
    goal: str | None = Field(None, max_length=1000)
    description: str | None = Field(None, max_length=4000)


class ConversationCreate(Input):
    title: ShortText = "Новый диалог"


class ConversationUpdate(Input):
    title: ShortText


class MessageCreate(Input):
    content: LongText
    local: bool = False


class QuizCreate(Input):
    topic: ShortText
    num_questions: Annotated[StrictInt, Field(ge=1, le=10)] = 5


class AttemptCreate(Input):
    answers: dict[int, AnswerIndices] = Field(min_length=1, max_length=10)


class QuestionDraft(Input):
    text: LongText
    options: list[ShortText] = Field(min_length=2, max_length=6)
    correct_options: AnswerIndices
    explanation: LongText
    source_id: ShortText

    @model_validator(mode="after")
    def valid_choices(self):
        if len(set(option.casefold() for option in self.options)) != len(self.options):
            raise ValueError("Варианты ответа должны быть различны.")
        if len(set(self.correct_options)) != len(self.correct_options) or any(
            not 0 <= index < len(self.options) for index in self.correct_options
        ):
            raise ValueError("Неверные индексы правильных ответов.")
        return self


class QuizDraft(Input):
    questions: list[QuestionDraft] = Field(min_length=1, max_length=10)


class TutorDraft(Input):
    answer: LongText | None
    kind: Literal["study", "conversation"] = "study"


class TopicDraft(Input):
    name: ShortText
    prerequisites: list[ShortText] = Field(default_factory=list, max_length=15)


class TopicPlan(Input):
    topics: list[TopicDraft] = Field(min_length=1, max_length=15)
