# M5 limitations

This is acceptance of a local simulated system under recorded inputs and explicit trusted keys. It is not proof of real account balances, market-price truth, brokerage settlement, investment suitability, legal nonrepudiation, or production security. Initial holdings, quotes, registry, local clock, operating system and key custody are trusted inputs. No real accounts, real money, model API or publication was used.

Local signed checkpoints establish completeness through a selected retained head, not externally anchored history. They cannot prove events never received, never durably recorded, rolled back before commit, or occurring after that head. Total signer/host compromise remains outside the model. SQLite append-only triggers are not protection from an administrator replacing the database.

The verifier independently implements business calculations but shares authorship and specification with the producer; this is not an external human audit or formal proof. It shares only canonical/hash primitives, public registry data, standard libraries and the cryptographic library, not production business logic.

V1 verification loads a bounded JSON bundle (64 MiB maximum), rather than streaming unlimited history. The 32.9 MB test used about 208.4 MiB of verifier process memory. Aggregate process-tree peak was not measured. Actual language models remain NOT_RUN. Legacy diagnostics lacking required facts remain INCOMPLETE_EVIDENCE. M6 was not started.
