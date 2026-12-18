# files

Proved I/O for a `main` that reads some whole files and its whole standard input, then writes standard output.
`bazel build //files` proves the crate, and `bazel build //files:demo` proves and links a small program that uses it.

## The functions

| Function | What its contract says of its own calls |
|---|---|
| `read_file(path: &[u8]) -> Option<Vec<u8>>` | One `openat(AT_FDCWD, path + "\0", O_RDONLY\|O_NOCTTY\|O_CLOEXEC, 0)`, reads of the descriptor that it gave, and one `close` of it. `Some(bytes)`: `ReadsFile path calls bytes`. `None`: a call failed, or the path was bad and no call was made. |
| `read_input() -> Option<Vec<u8>>` | Only reads of descriptor 0. `Some(bytes)`: `ReadsWhole 0 calls bytes`. `None`: a read failed. |
| `read_rest(descriptor: u32) -> Option<Vec<u8>>` | The same, for any descriptor. |
| `write_all(descriptor: u32, bytes: &[u8]) -> bool` | Only writes to the descriptor. `true`: `Wrote descriptor calls bytes`. `false`: a write failed. |
| `is_path(text: &[u8]) -> bool` | No calls. Whether Linux takes the text as a path. |

Each says in its `ensures io` that its calls are `calls`, with `io.old ++ calls ≡ io.new`, and in its `always io`
only what its calls so far have been (`Visiting`, `Reading`, `Writing`). So the functions don't need to know
which paths a program may open. `specs/Lemmas.antt` turns that into `Safe` for the caller.

Reading is linear: each read asks for at least 1 MiB, and the buffer grows by at least as much as it holds.
The demo reads a 548 MB file in 0.3 s, with a peak resident size of 650 MB.

## The predicates (`specs/Claims.antt`)

- `Safe paths calls`: each call was allowed given the ones before it (`IsAllowed`). It can be an `openat` of one of
  `paths` to read (as above), a `read` of descriptor 0 or of a descriptor that such an open gave, a `write` to 1 or 2,
  or a `close` of a descriptor that such an open gave.
- `ReadsWhole descriptor calls bytes`: the calls were reads of the descriptor, and got `bytes` in the order they
  returned them. Each got at least one byte except the last, which got none.
- `ReadsFile path calls bytes`: an open of the path, `ReadsWhole` of the descriptor that it gave, and a close of
  it. The close may fail.
- `ReadsFiles paths calls contents`: `ReadsFile` of each path, in order.
- `ReadAll paths calls contents input`: `ReadsFiles`, then `ReadsWhole 0` with `input`.
- `Wrote descriptor calls bytes`: the calls were writes to the descriptor, none failed, and they wrote `bytes`.
- `Served paths calls contents input out`: `ReadAll`, then `Wrote 1` with `out`, and no other call.
- `Failed calls`: some call gave an error.
- `HasBadPath paths`: one of the paths has a zero byte or 4096 bytes or more, so Linux won't take it.
- `Exits paths Unusable Answers Refuses status calls`:
  - status 0: `Served paths calls contents input out` and `Answers contents input out`, for some `contents`, `input`, `out`;
  - any other status: `Failed calls`, or `Unusable`, or `HasBadPath paths`, or the calls start with
    `ReadAll paths front contents input` and `Refuses contents input`.

### (a) and (b) in plain words

`main`'s `always io { Own (Safe paths) io.log }` says (a). After each of the program's system calls,
other than those for memory and threads, it has opened only the paths in `paths`, and only to read. It has read
only standard input and descriptors that those opens gave, written only to standard output and standard error,
closed only descriptors that those opens gave, and made no other call.

Its `ensures io { Exits paths Unusable Answers Refuses result (all_calls io.log) }` says (b). If it exits with 0,
it read each file whole, in order, then standard input whole, then wrote `out` to standard output. The
contents, `input` and `out` are the bytes that the calls in the log moved, and `Answers` holds of them.
If it exits with any other status, a call failed, or the arguments were unusable, or a path was bad, or it read
everything whole and `Refuses` holds of what it read.

## How a `main` uses it

The demo is `demo/src/main.rt`, with its proof in `demo/proofs/Main.antt`. Its contract:

```rattle
#[never_panics]
fn main() -> u8
    always io { Own (Safe (specs.paths_in this-call.inputs.arguments)) io.log }
    ensures io {
        Exits (specs.paths_in this-call.inputs.arguments) (specs.TooFew this-call.inputs.arguments)
          specs.Answers specs.Refuses result (all_calls io.log)
    }
```

`demo/specs/Lib.antt` defines `paths_in` (arguments 1 to 3), `TooFew` (fewer than three arguments),
`Answers` (`out` is the four lengths in decimal) and `Refuses` (never). `demo/proofs/Guarantee.antt` checks
what the verdict claims, so the build fails if `main` loses a clause.

For vespr's `main`, `paths` is the same, `Answers` is `λ contents input out. Prints w v m arg input out` with
the three contents and `arg` being argument 4, and `Refuses` is the Spec's `Refuses`. These are at `Type 1`,
which `Exits` allows. `Unusable` can say that there are too few arguments. If `main` should also stop
before reading when N isn't a number, `Unusable` can say that too, since the Spec refuses that whatever the files hold.

The proof of each call's `always` goal is one lemma from `specs/Lemmas.antt`:

```antt
own_steps λ _ visit. visiting_safely paths named safe visit     -- read_file; named : Mem path paths
own_steps λ _ reading. reading_input_safely paths safe reading  -- read_input
own_steps λ _ writing. writing_safely paths (inl refl) safe writing  -- write_all to 1; (inr refl) for 2
```

`safe : Safe paths io.old` comes from the earlier calls' `ensures io`, in the same way. A return needs
`rw (only_own ends) ..`, then the parts of `Exits` from each call's `ensures io`. `demo/proofs/Main.antt` has all
of it.

## Limits

- The claim is about the calls that Rattle logs. The runtime's own startup calls (`sysinfo`, `getrlimit`,
  `rt_sigprocmask`, `rt_sigaction` for `SIGPIPE`) and calls for memory and threads aren't among them. `strace` of
  the demo shows nothing else.
- Descriptors are numbers, so "reads only those files" means reads of descriptor 0, or of a number that an
  allowed open gave earlier. If the parent closed standard input, an open may give 0, and a read of 0 then reads
  that file, which is still allowed.
- A read that a signal interrupts fails with `EINTR`, and these functions give up. That is a failed call, so
  status 1 is still allowed.
- Rattle's model doesn't cover opening special files such as `/proc/self/mem`.
- `read_rest` keeps the buffer's capacity, which can be up to about twice the file.
