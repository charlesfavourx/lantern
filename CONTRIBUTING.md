# Contributing to Lantern

Start with a reproducible failure or a concrete use case. Open an issue before broad changes. Include expected behavior, actual behavior, and a minimal input.

Run the tests from the repository root:

```sh
python -m unittest discover -s tests -v
```

Keep runtime dependencies optional unless the feature needs them. Add regression tests that demonstrate observable behavior, document limits, and describe any compatibility changes. Never include credentials or real customer data in fixtures. AI-assisted contributions are welcome when reviewed and understood by their author.
