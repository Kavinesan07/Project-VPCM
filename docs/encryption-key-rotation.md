# Encryption Key Rotation Note (`FIELD_ENCRYPTION_KEY`)

VPCM encrypts `vendors.bank_account_number` at rest with Fernet (`cryptography.fernet.Fernet`) using `settings.FIELD_ENCRYPTION_KEY` in [encryption.py](file:///C:/VPCM/Project-VPCM/backend/app/core/encryption.py).

## Zero-Downtime Rotation Procedure

1. **Generate a new Fernet key:**
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. **Stage `MultiFernet` decryption during rollout:**
   Configure the application with `[NEW_KEY, OLD_KEY]` inside `cryptography.fernet.MultiFernet`:
   - New writes (`encrypt`) use `NEW_KEY`.
   - Existing reads (`decrypt`) automatically accept tokens encrypted under either `NEW_KEY` or `OLD_KEY`.
3. **Re-encrypt stored rows in batches (maintenance job):**
   - Iterate `SELECT id, bank_account_number FROM vendors WHERE bank_account_number IS NOT NULL` (and any unmasked `new_values` inside pending `vendor_change_requests` with `change_type = 'BANK'`).
   - Run `MultiFernet.rotate(token)` (or decrypt with `OLD_KEY` and re-encrypt with `NEW_KEY`) inside small transactions, keeping `bank_account_last4` unchanged.
4. **Verify & Retire Old Key:**
   - Confirm zero rows remain decryptable only by `OLD_KEY`.
   - Update `FIELD_ENCRYPTION_KEY` in `.env` / secret store to `NEW_KEY` only and restart backend workers.
