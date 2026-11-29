import asyncpg
from bot.config import settings

POOL: asyncpg.Pool | None = None


async def init_db() -> None:
    global POOL
    POOL = await asyncpg.create_pool(dsn=settings.database_url, min_size=1, max_size=10)

    async with POOL.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS roles (
                id SERIAL PRIMARY KEY,
                name VARCHAR(32) UNIQUE NOT NULL,
                hierarchy_level INT UNIQUE NOT NULL,
                permissions JSONB DEFAULT '{}'::jsonb
            );

            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                telegram_id BIGINT UNIQUE NOT NULL,
                member_code VARCHAR(24) UNIQUE NOT NULL,
                username VARCHAR(64),
                display_name VARCHAR(128) NOT NULL,
                bio TEXT DEFAULT '',
                role_id INT REFERENCES roles(id),
                message_count INT DEFAULT 0,
                joined_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS memberships (
                id SERIAL PRIMARY KEY,
                user_id INT UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                status VARCHAR(24) NOT NULL DEFAULT 'Active',
                updated_by BIGINT,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS warnings (
                id SERIAL PRIMARY KEY,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                issued_by BIGINT NOT NULL,
                category VARCHAR(64) NOT NULL,
                level INT NOT NULL DEFAULT 1,
                reason TEXT NOT NULL,
                active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS moderation_logs (
                id SERIAL PRIMARY KEY,
                target_telegram_id BIGINT,
                actor_telegram_id BIGINT NOT NULL,
                action VARCHAR(64) NOT NULL,
                details TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS filter_categories (
                id SERIAL PRIMARY KEY,
                name VARCHAR(64) UNIQUE NOT NULL,
                default_level INT NOT NULL DEFAULT 1,
                description TEXT
            );

            CREATE TABLE IF NOT EXISTS forbidden_words (
                id SERIAL PRIMARY KEY,
                word VARCHAR(128) UNIQUE NOT NULL,
                category_id INT REFERENCES filter_categories(id) ON DELETE SET NULL,
                level INT NOT NULL DEFAULT 1,
                created_by BIGINT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS filter_exemptions (
                id SERIAL PRIMARY KEY,
                exemption_type VARCHAR(24) NOT NULL, -- 'word', 'user', 'role'
                target_value VARCHAR(128) NOT NULL,
                created_by BIGINT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS reports (
                id SERIAL PRIMARY KEY,
                reporter_id BIGINT NOT NULL,
                reported_id BIGINT NOT NULL,
                reason TEXT NOT NULL,
                status VARCHAR(24) DEFAULT 'Open',
                resolved_by BIGINT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS events (
                id SERIAL PRIMARY KEY,
                title VARCHAR(160) NOT NULL,
                description TEXT,
                event_time TIMESTAMPTZ NOT NULL,
                created_by BIGINT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id SERIAL PRIMARY KEY,
                event_id INT REFERENCES events(id) ON DELETE CASCADE,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                status VARCHAR(24) DEFAULT 'Present',
                checked_in_at TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE(event_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS characters (
                id SERIAL PRIMARY KEY,
                user_id INT REFERENCES users(id) ON DELETE CASCADE,
                char_name VARCHAR(128) NOT NULL,
                bio TEXT DEFAULT '',
                relations JSONB DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS faceclaims (
                id SERIAL PRIMARY KEY,
                user_id INT UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                character_id INT REFERENCES characters(id) ON DELETE SET NULL,
                face_name VARCHAR(128) UNIQUE NOT NULL,
                claimed_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS announcements (
                id SERIAL PRIMARY KEY,
                title VARCHAR(160) NOT NULL,
                content TEXT NOT NULL,
                created_by BIGINT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id SERIAL PRIMARY KEY,
                event_type VARCHAR(64) NOT NULL,
                recipient_id BIGINT,
                payload TEXT NOT NULL,
                sent_at TIMESTAMPTZ DEFAULT NOW()
            );

            CREATE TABLE IF NOT EXISTS bot_settings (
                key VARCHAR(64) PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)

        # Seed Hierarki Staff
        roles_seed = [
            ("Founder", 1),
            ("Co-Founder", 2),
            ("Head Administrator", 3),
            ("Administrator", 4),
            ("Moderator", 5),
            ("Member", 6),
        ]
        for role_name, level in roles_seed:
            await conn.execute(
                """
                INSERT INTO roles (name, hierarchy_level)
                VALUES ($1, $2)
                ON CONFLICT (name) DO NOTHING
                """,
                role_name,
                level,
            )

        # Seed Akun Founder pertama dari OWNER_ID di Railway Variables
        founder_code = f"{settings.member_id_prefix}-0001"
        founder_user_id = await conn.fetchval(
            """
            INSERT INTO users (telegram_id, member_code, display_name, role_id)
            VALUES (
                $1,
                $2,
                $3,
                (SELECT id FROM roles WHERE name = 'Founder')
            )
            ON CONFLICT (telegram_id) DO UPDATE SET
                role_id = (SELECT id FROM roles WHERE name = 'Founder')
            RETURNING id
            """,
            settings.owner_id,
            founder_code,
            "Founder",
        )

        await conn.execute(
            """
            INSERT INTO memberships (user_id, status)
            VALUES ($1, 'Active')
            ON CONFLICT (user_id) DO NOTHING
            """,
            founder_user_id,
        )
