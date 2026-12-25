# Contributing to scitex-courier

## Code from outside

The terms for outside contributions are not settled yet. Please open an issue before you write code.

## Reporting a problem

- Look through the [open issues](https://github.com/scitex-ai/scitex-courier/issues) first.
- Say which version, which Python and which operating system you use, and on what file system the folders are.
- Never attach a private key, a message or a real file. A message holds the key of its file.

## Development

```bash
git clone https://github.com/scitex-ai/scitex-courier.git
cd scitex-courier
make install
make lint test
```

- A module `src/scitex_courier/_name.py` has its tests in `tests/scitex_courier/test__name.py`.
- Tests use real keys, real files and real faults. Mocks are not allowed.
- One test shows one thing: a name that says it, the comments Arrange, Act and Assert, one assertion.
- A change of the message format or of the cryptography needs an issue first.

## Pull requests

Open them against `develop`, with a line in [CHANGELOG.md](CHANGELOG.md). The checks have to pass.

## License

The package is licensed under AGPL-3.0, see [LICENSE](LICENSE).
