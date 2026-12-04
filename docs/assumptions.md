# Assumptions & Limitations

## Product Assumptions

1. **User-Initiated Actions Only**
   - All trading and on-chain actions must be explicitly triggered by user commands
   - No background automation, bots, or scheduled tasks
   - Anti-bot protection implemented via explicit confirmations

2. **Subscription Model**
   - Prepaid subscription model with crypto payment
   - Subscription required to access trading features
   - Manual activation after on-chain confirmation

3. **Demo Adapters**
   - Adapters issue real HTTP calls to the venue endpoints, but no funds move: the
     GMX order request carries no signing account, and the Uniswap adapter records a
     fabricated transaction hash instead of a broadcast result
   - Real integration would require wallet connection and signature handling
   - Positions and PnL are read from the platform database, not from chain state

4. **Database**
   - SQLite for local demonstration
   - In production, would use PostgreSQL or similar
   - Schema designed for easy migration

5. **Security**
   - Telegram user identity for authentication
   - Signing keys for user wallets are never stored; the only key material is the
     operator-supplied `DEPOSIT_MNEMONIC` in the environment, and the database keeps
     the derived address index rather than the key
   - Risk limits enforced on all trades

## Current Limitations

1. **Payment Verification**
   - `PaymentVerifier` polls the configured RPC for the receipt, the value or the
     ERC-20 `Transfer` log, and counts confirmations from block height
   - An invoice is credited only for the amount, token and address it itself issued
   - Without `PAYMENT__RPC_URL_*` for the network, no invoice for that network is created

2. **Trading**
   - Only quote-to-trade flow implemented
   - No real order book or execution
   - Position tracking is basic

3. **Airdrop**
   - Eligibility rules are configurable but basic
   - No real on-chain checking
   - Progress tracking is manual

4. **Telegram Bot**
   - Mini App not fully implemented
   - Basic command handlers only

## Future Enhancements

1. **Real Wallet Integration**
   - Wallet connect for transactions
   - Balance management

2. **Real DEX Integration**
   - Live price feeds
   - Actual trade execution

3. **Payment Providers**
   - Stripe-like crypto payment processors
   - Fiat on-ramps

4. **Analytics**
   - Portfolio tracking
   - PnL analytics
