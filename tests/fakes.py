from dataclasses import dataclass
from typing import Any, Sequence

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.tools import BaseTool
from langchain_core.embeddings import DeterministicFakeEmbedding
from pydantic import BaseModel, Field


@dataclass(frozen=True)
class FakeToolCall:
    name: str
    args: dict[str, Any]


def fake_embeddings() -> DeterministicFakeEmbedding:
    return DeterministicFakeEmbedding(size=64)


class FakeChatModel(BaseChatModel):
    responses: list[str | FakeToolCall | AIMessage] = Field(default_factory=list)
    structured_responses: list[Any] = Field(default_factory=list)
    received_messages: list[list[BaseMessage]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "quickbasket-fake-chat-model"

    def bind_tools(
        self,
        tools: Sequence[BaseTool | type | dict[str, Any]] | Sequence[Any],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self

    def with_structured_output(
        self,
        schema: dict[str, Any] | type,
        *,
        include_raw: bool = False,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        def produce_output(input_value: Any) -> Any:
            messages = _messages_from_input(input_value)
            if messages is not None:
                self.received_messages.append(messages)
            if not self.structured_responses:
                raise RuntimeError("No scripted structured response remains.")

            response = self.structured_responses.pop(0)
            parsed = _parse_structured_response(schema, response)
            if include_raw:
                raw = AIMessage(content=str(response))
                return {"raw": raw, "parsed": parsed, "parsing_error": None}
            return parsed

        return RunnableLambda(produce_output)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received_messages.append(list(messages))
        if not self.responses:
            raise RuntimeError("No scripted chat response remains.")

        response = self.responses.pop(0)
        if isinstance(response, str):
            message = AIMessage(content=response)
        elif isinstance(response, FakeToolCall):
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": response.name,
                        "args": response.args,
                        "id": f"call_{len(self.received_messages)}",
                    }
                ],
            )
        else:
            message = response
        return ChatResult(generations=[ChatGeneration(message=message)])


def _messages_from_input(input_value: Any) -> list[BaseMessage] | None:
    if isinstance(input_value, list) and all(
        isinstance(message, BaseMessage) for message in input_value
    ):
        return list(input_value)
    if isinstance(input_value, dict):
        messages = input_value.get("messages")
        if isinstance(messages, list) and all(
            isinstance(message, BaseMessage) for message in messages
        ):
            return list(messages)
    return None


def _parse_structured_response(schema: dict[str, Any] | type, response: Any) -> Any:
    if isinstance(schema, type) and issubclass(schema, BaseModel):
        if isinstance(response, schema):
            return response
        return schema.model_validate(response)
    return response
