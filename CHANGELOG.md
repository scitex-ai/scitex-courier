# Changelog

All notable changes to `scitex-courier` are written down here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0]

- Stage pieces inside their destinations with ZIP-compatible timestamps, validate hashes and signed piece names, and create separate RSA signing and encryption keys while continuing to read older single-key files.

## [0.2.0] - 2026-12-31

Still a prototype.

### Added
- `fetch` and `fetch-pieces` bring the pieces from several relays (ordinary web servers) at the same time. They check
  each piece before it is saved, go on after a break, and keep to a speed limit.
- `wrap(..., expires=...)` and `seal-file --valid-hours`: after that time the devices refuse the message (`Expired`).
  Messages without a time limit are the same as in 0.1.0; 0.1.0 refuses a message that has one.
- `Desk` keeps the messages back until a device asks. Until then the sender can cancel it.
- `offer-file`, `cancel-device`, `serve-pieces` and `receive-file` (`PieceServer`, `Inbox`): both sides over HTTP. The
  receiver fetches all pieces, then asks for the key, then restores, and goes on after a break.
- `serve-status` (`StatusServer`): a page with the state of all deliveries, the same as JSON, and the log.
- A private key can be locked with a passphrase, the hardware number of the machine and a TPM (`create-device --lock`,
  `--passphrase-file`, `KeyFile`), so that a copy of the disk is of no use. Key files without a lock stay as they were.
- `containers/Dockerfile`: a container without a shell and without GPL parts beside scitex-courier itself; the build
  lists the licences and checks them.
- `check-machine` (`check_machine`): tries whole deliveries with planted faults on the machine it runs on.
- `seal(..., max_pieces=...)`: a lower or higher limit for the number of pieces.
- `announce` and `read_notice`: a signed list of the pieces, so that a device fetches and checks them before it has
  the key.

### Changed
- `seal` refuses pieces over 64 MiB and files of more than 1,048,576 pieces: no receiver takes them by default.

### Fixed
- The source package contains `.github/ci/check-tag.sh`, which one of its tests runs. Without it, that test failed
  when the tests were run from the source package.

## [0.1.0] - 2026-12-25

First version, a prototype.

### Added
- `create_device`, `seal`, `wrap`, `unwrap` and `restore`: a file becomes encrypted pieces of one size, and each
  receiving device gets a signed message with the key.
- The command line `scitex-courier` with `create-device`, `seal-file`, `list-pieces` and `restore-file`.

### Corrected before the first release
- `seal` and `restore` sync the folder after the renames, so that the names outlive a power loss.
- A private key file of your own that cannot be read is a `ValueError`; it was reported as `Untrusted`.
- RSA keys of the other side with less than 3072 bits are refused.
