from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class EmailRequest(BaseModel):
    email: EmailStr


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


class PasswordResetRequest(BaseModel):
    token: str = Field(min_length=20, max_length=4096)
    password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    email_verified: bool = False


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class BotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    business_name: str = Field(default="", max_length=160)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(default="Seja útil, claro e cordial.", max_length=4000)
    welcome_message: str = Field(default="Olá! Como posso ajudar?", max_length=500)
    color: str = Field(default="#6d5dfc", pattern=r"^#[0-9a-fA-F]{6}$")
    allowed_domains: list[str] = Field(default_factory=list, max_length=20)
    is_active: bool = True
    fallback_message: str = Field(default="", max_length=500)
    ai_provider: str = Field(default="openai", max_length=100)
    ai_model: str = Field(default="gpt-4o-mini", max_length=100)
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_response_tokens: int = Field(default=600, ge=1)
    retrieval_config: str = Field(default="{}")


class BotUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    business_name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, max_length=4000)
    welcome_message: str | None = Field(default=None, max_length=500)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    allowed_domains: list[str] | None = None
    is_active: bool | None = None
    fallback_message: str | None = Field(default=None, max_length=500)
    ai_provider: str | None = Field(default=None, max_length=100)
    ai_model: str | None = Field(default=None, max_length=100)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_response_tokens: int | None = Field(default=None, ge=1)
    retrieval_config: str | None = Field(default=None)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    visitor_id: str = Field(min_length=1, max_length=100)
    conversation_id: int | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    size_chars: int = 0
    created_at: str = ""
    indexing_status: str = "ready"
    index_job: dict | None = None


class BotOut(BaseModel):
    id: int
    name: str
    business_name: str
    description: str
    instructions: str
    welcome_message: str
    color: str
    allowed_domains: list[str] = Field(default_factory=list)
    created_at: str
    document_count: int = 0
    is_active: bool = False
    is_published: bool = False
    published_at: str | None = None
    fallback_message: str = ""
    ai_provider: str = "openai"
    ai_model: str = "gpt-4o-mini"
    temperature: float = 0.7
    max_response_tokens: int = 600
    retrieval_config: dict = Field(default_factory=dict)


class ChatOut(BaseModel):
    conversation_id: int
    answer: str


class SourceReference(BaseModel):
    document_id: int
    document_name: str
    excerpt: str


class PlaygroundChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_history: list[dict[str, str]] = Field(default_factory=list)


class PlaygroundChatOut(BaseModel):
    answer: str
    sources: list[SourceReference] = Field(default_factory=list)
    retrieval_mode: str = "lexical"
    provider_status: str = "available"


class PublishingStatus(BaseModel):
    is_published: bool
    published_at: str | None = None
    is_active: bool
    embed_snippet: str | None = None


class BotPublishResponse(BaseModel):
    is_published: bool
    published_at: str
    message: str


class BotUnpublishResponse(BaseModel):
    is_published: bool
    message: str


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: str
    content: str
    created_at: str


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    visitor_id: str
    created_at: str
    message_count: int = 0
    last_message: MessageOut | None = None
    messages: list[MessageOut] | None = None


class ConversationListOut(BaseModel):
    conversations: list[ConversationOut]
    next_cursor: int | None = None


class ConversationDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    visitor_id: str
    created_at: str
    messages: list[MessageOut] = Field(default_factory=list)
    next_cursor: int | None = None


class ConversationDeleteOut(BaseModel):
    message: str
