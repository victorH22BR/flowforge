# Changelog

All notable changes to FlowForge will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2024-12-24

### Added
- Initial public release of FlowForge
- RAG-powered chatbot platform with document upload and indexing
- Support for PDF, TXT, Markdown, and CSV document formats
- Full-text search with SQLite FTS5 integration
- Worker-based document indexing with automatic lease management
- User authentication with JWT tokens
- Chatbot management (create, edit, delete)
- Widget publishing for embedding chatbots on external sites
- Conversation persistence and history
- Rate limiting and security controls
- Health check endpoints for monitoring
- Docker Compose deployment for easy local installation
- PostgreSQL production deployment support

### Security
- SECRET_KEY is required in production mode (no insecure defaults)
- CORS configuration required for production deployments
- CSRF protection enabled
- Secure cookie handling for authentication
- Rate limiting on authentication endpoints
- Widget capability tokens for public chatbots

### Changed
- Improved migration path resolution for database initialization
- Enhanced validation for required production environment variables

## [0.1.0] - 2024-12-15

### Added
- Initial development release
- Core RAG functionality
- Document processing and chunking
- Vector search and similarity retrieval
- Chatbot creation and management
- Basic authentication system
- WebSocket-based chat interface
- REST API for all core functionality

[1.0.0]: https://github.com/victorH22BR/flowforge/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/victorH22BR/flowforge/releases/tag/v0.1.0