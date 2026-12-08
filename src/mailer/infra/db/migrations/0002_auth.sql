ALTER TABLE otp_challenges ADD COLUMN last_attempt_at TEXT;
ALTER TABLE users ADD COLUMN locked_until TEXT;
CREATE INDEX sessions_user_id ON sessions(user_id);
CREATE INDEX otp_challenges_user_created ON otp_challenges(user_id, created_at);
