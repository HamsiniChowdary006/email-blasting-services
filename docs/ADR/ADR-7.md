# ADR-7

Decision: Load a working-directory `.env` only when `MAILER_LOAD_DOTENV=1`.
Reason: Local development can opt into standard-library configuration without overriding real environment variables or adding a dependency.
