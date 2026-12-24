# Contributing

Thank you for your interest. The most useful contributions are errors in the methodology, with an example
that shows them.

## Reporting a problem

Say what you expected, what happened and how to repeat it. For a wrong figure, attach the JSON of the
experiment (*Export* in its page) and explain where the correct figure comes from: a formula, a paper or
another program.

## Proposing a change

1. For anything large, open an issue first.
2. Prepare the environment as described in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
3. Write a test that fails without the change. For calculations, the expected value must come from
   somewhere other than the code being tested.
4. Run all the checks.
5. Update the document that describes the behaviour and the [CHANGELOG](CHANGELOG.md).

## What will not be accepted

- Connections to brokers or execution of real orders.
- Data whose terms do not allow redistribution, or whose origin is not known.
- Results without the configuration and data needed to reproduce them.
- Weaker defaults that make results look better.
- Credentials, even expired ones.

Contributions are published under the [MIT licence](LICENSE).
