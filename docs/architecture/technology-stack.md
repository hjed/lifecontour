# Technology Stack - Lifecontour

This document outlines the technology choices optimized for AI assistant understanding and development ease.

## Backend Technology Stack

### Runtime and Language
- **Runtime**: Python 3.14+
- **Language**: Python with type hints
- **Dependency Management**: UV (modern, fast Python package manager)
- **Package Configuration**: pyproject.toml with UV

### Web Framework and API
- **Web Framework**: FastAPI (excellent AI assistant support, automatic docs)
- **API Standard**: JSON API specification compliance
- **API Documentation**: FastAPI automatic OpenAPI/Swagger generation
- **Request Validation**: Pydantic v2 for clear, explicit validation
- **Middleware**: FastAPI built-in CORS, custom rate limiting

### Database and Queries
- **Database**: PostgreSQL 18 (production-ready, Docker-friendly; the SQL needs 16 or later)
- **Query Layer**: SQLAlchemy Core (explicit SQL, no ORM magic)
- **Migrations**: Alembic for clear, readable SQL migration files
- **Database Driver**: psycopg2-binary (simple, reliable)
- **Connection**: Direct SQLAlchemy connection (optimized for clarity)

### Authentication and Security
- **Authentication**: OAuth2-only authentication using Authlib with configurable providers
- **OAuth Providers**: Configurable support for GitHub, Microsoft, Discord, and generic OAuth2 providers
- **Session Management**: Secure session cookies with proper flags (post-OAuth login)
- **No Password Storage**: Eliminates password-based authentication entirely for enhanced security
- **API Security**: FastAPI built-in security, custom rate limiting

### External Integrations
- **HTTP Client**: httpx (async-native, FastAPI compatible)
- **Google APIs**: google-api-python-client (official SDK)
- **MCP Protocol**: FastMCP library - [FastMCP Docs](https://gofastmcp.com/llms.txt)
- **Immich Integration**: Direct REST API calls with httpx
- **Strava Integration**: Direct REST API calls with httpx
- **Firefly III Integration**: Direct REST API calls with httpx
- **Task Queue**: ARQ (asyncio-native, Redis-backed)
- **Search Engine**: MeiliSearch with official Python SDK (meilisearch-python)

### Search and Event Processing
- **Search Engine**: MeiliSearch 1.38+ (fast, typo-tolerant search)
- **Search Client**: meilisearch-python (official Python SDK)
- **Search Architecture**: Event-driven indexing via transactional outbox pattern
- **Event Publishing**: Transactional outbox pattern with FastAPI background tasks
- **Event Storage**: PostgreSQL outbox table (same database as main data)
- **Background Processing**: FastAPI background tasks (every 10 seconds)
- **Search Performance**: Target <50ms response times

### Task Queue and Background Processing
- **Task Queue**: ARQ (asyncio-native, Redis-backed)
- **Queue Backend**: Redis 7+ (lightweight, battle-tested)
- **Worker Processes**: Isolated per integration for dependency separation
- **Task Scheduling**: Cron-like scheduling for periodic syncs
- **Task Monitoring**: ARQ built-in monitoring and retry mechanisms

### Logging and Observability
- **Logging**: Python standard library logging (simple, clear)
- **Observability**: OpenTelemetry Python SDK
- **Monitoring**: Custom FastAPI middleware
- **Health Checks**: FastAPI health endpoints

### Testing Framework
- **Unit Testing**: pytest with pytest-asyncio
- **Test Coverage**: Focus on critical business logic
- **Mocking**: pytest-mock for external dependencies
- **Test Database**: PostgreSQL test database

## Frontend Technology Stack

### Framework and Language
- **Framework**: Next.js 14+ with React 18+ (clear separation from Python backend)
- **Language**: TypeScript with strict mode
- **Build Tool**: Next.js built-in
- **Runtime**: Node.js 26+ (use `nvm use` to activate — see `.nvmrc`)
- **Package Manager**: pnpm 11+ (separate from backend UV setup)

### Styling and UI
- **Styling**: Tailwind CSS v4
- **UI Components**: shadcn/ui (excellent AI assistant support)
- **Icons**: Lucide React
- **Responsive Design**: Mobile-first with Tailwind
- **Drag and Drop**: dnd-kit (`@dnd-kit/core`, `@dnd-kit/sortable`, `@dnd-kit/utilities`, `@dnd-kit/modifiers`) through the shadcn-registry sortable `@diceui/sortable` (`src/components/ui/sortable.tsx`, which also uses `@base-ui/utils`), chosen for its keyboard sensor, screen-reader announcements and touch support

### State Management
- **State Management**: Zustand (simple, AI-friendly patterns)
- **Server State**: TanStack Query for API caching
- **Form State**: React Hook Form with Zod validation
- **Local Storage**: Zustand persist middleware

### Development Tools
- **Type Checking**: TypeScript strict mode
- **Linting**: ESLint (separate config from backend)
- **Formatting**: Prettier

## Project Structure (AI-Optimized)

### Clear Separation Architecture
```
lifecontour/
├── backend/                      # Python FastAPI application
│   ├── app/
|   |   |── core/                 # Core Domain Logic
|   |   |   |── contacts/        # Contact Domain Logic
|   |   |   |   |── adapters/    # Interfaces with apis, sql, events, etc
|   |   |   |   |   |── api/     # External API clients
|   |   |   |   |   |── sql/     # Database repositories
|   |   |   |   |   |── events/  # Event publishing and receiving adapters
|   |   |   |   |── models/      # Domain models
|   |   |   |── calendar/        # Calendar Domain Logic
|   |   |   |── journal/         # Journal Domain Logic
|   |   |── infrastructure/      # Common code for Database, Events, etc.
|   |   |   |── search/          # MeiliSearch integration
|   |   |   |── events/          # Outbox pattern implementation
|   |   |   |── auth/            # Session management
│   │   ├── api/                 # FastAPI route handlers
│   │   |   ├── auth/            # Authentication endpoints
│   │   |   ├── contacts/        # Contact CRUD endpoints
│   │   |   ├── search/          # Search endpoints
│   │   |   ├── dependencies.py  # Service factories and DI
│   │   |   └── schemas/         # Pydantic request/response models
│   │   ├── migrations/          # SQL queries and migrations
│   │   └── mcp/                 # MCP server implementation
│   ├── integration_workers/     # Background worker processes
│   │   ├── google/     # Google Contacts worker
│   │   ├── immich/              # Immich worker
│   │   ├── strava/              # Strava worker
│   │   └── firefly_iii/         # Firefly III worker
│   ├── tests/                    # pytest test suite
│   |   ├── unit/                 # Unit tests
│   │   ├── integration/          # Integration tests
│   │   └── e2e/                  # End-to-end tests
│   └── pyproject.toml            # UV dependencies
├── frontend/                     # Next.js TypeScript application
│   ├── src/
│   │   ├── app/                  # Next.js app router
│   │   ├── components/           # React components
│   │   ├── lib/                  # Utilities and API clients
│   │   └── types/                # TypeScript interfaces
│   ├── tests/                    # React Testing Library tests
│   └── package.json              # pnpm dependencies
|── docker-compose.yml            # Multi-container setup
|── docs/                         # All documentation
|   ├── architecture/             # Architecture documentation
|   ├── examples/                 # Code examples and patterns
|   ├── tasks.md                  # Task tracking and agile development
|   └── ...                       # Other documentation
```

### Container Architecture
- **Backend Container**: Python FastAPI with UV
- **Frontend Container**: Next.js with pnpm
- **Database Container**: PostgreSQL 18
- **Search Container**: MeiliSearch 1.38+
- **Queue Container**: Redis 7+ for ARQ task queue
- **Worker Containers**: Separate containers per integration (optional)
- **Reverse Proxy**: Supplied by the deployment; not part of this repository

## Testing Strategy

### High-Level Testing Approach
- **Test-Driven Development**: Write tests before implementation
- **Multi-Layer Testing**: Unit, integration, and end-to-end testing
- **Real Database Testing**: Docker PostgreSQL for production parity
- **Quality Gates**: Comprehensive linting and type checking

### Technology Choices
- **Backend**: pytest with pytest-asyncio for async testing
- **Frontend**: React Testing Library for component testing, Playwright for E2E
- **Database**: PostgreSQL test containers with transaction isolation
- **Mocking**: pytest-mock for external service dependencies

For detailed testing patterns, implementation guidelines, and examples, see [Testing Strategy](./testing-strategy.md).

## Development Tools

### Code Quality
- **Backend**: ruff (Python linting), black (formatting), mypy (type checking)
- **Frontend**: ESLint, Prettier, TypeScript strict mode
- **Separate Configs**: Independent linting setups for backend/frontend

### Development Setup
- **Backend**: UV for Python dependency management
- **Frontend**: pnpm 11+ for Node.js dependencies (requires Node.js 26+, use `nvm use`)
- **Containers**: Docker Compose for local development
- **Hot Reload**: FastAPI auto-reload, Next.js hot reload

## Deployment Strategy

### Multi-Container Docker Setup
- **Backend**: Python FastAPI with UV dependencies
- **Frontend**: Next.js with pnpm dependencies
- **Database**: PostgreSQL 18 with persistent volumes
- **Search**: MeiliSearch 1.38+ with persistent volumes
- **Queue**: Redis 7+ for task queue
- **Workers**: Integration worker processes (optional separate containers)
- **Proxy**: Your own reverse proxy for routing and SSL termination

### Development Environment
- **Local**: Docker Compose with hot reload
- **Testing**: Isolated containers with test databases
- **Production**: Container orchestration (Docker Compose or similar)

## Key AI Development Benefits

### Technology Stack Optimized for AI Assistants
| Component | Choice | AI Benefit |
|-----------|--------|------------|
| **Backend Language** | Python 3.14+ | Excellent AI assistant familiarity |
| **Backend Framework** | FastAPI | Clear patterns, automatic docs |
| **Database Queries** | SQLAlchemy Core | Explicit SQL, no ORM magic |
| **Frontend Framework** | Next.js + TypeScript | Well-established patterns |
| **UI Components** | shadcn/ui | Excellent AI support |
| **Package Managers** | UV (backend), pnpm (frontend) | Clear separation |
| **Database** | PostgreSQL | Production-ready, clear schemas |
| **Search Engine** | MeiliSearch | Fast, typo-tolerant, simple API |
| **Event Processing** | Outbox Pattern | Transactional safety, simple patterns |

### Core AI Benefits
1. **Clear Language Separation**: Python backend, TypeScript frontend
2. **Explicit Patterns**: No magic, everything is readable
3. **Simple Dependencies**: Standard libraries over complex abstractions
4. **Readable Code**: Optimized for understanding over performance
5. **Standard Conventions**: Well-known patterns AI assistants understand

## Related Documents

- [Architecture Overview](../architecture.md) - High-level system architecture
- [Domain Architecture](./domain-architecture.md) - Domain design patterns
- [Database Design](./database-design.md) - PostgreSQL schema design
- [Deployment Guide](./deployment-guide.md) - Docker deployment setup
