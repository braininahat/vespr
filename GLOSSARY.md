# Vespr

Vespr (said "vesper") is a neural-network library, written in Rattle, whose results are proved against the mathematics of the model. It starts with verified inference, a binary whose outputs are proved to match the model's Spec, and goes on to verified gradients.

## Language

### Meaning and proof

**Spec**:
The meaning of an Op or a program as a function over the real numbers. Every correctness claim is stated against a Spec.
_Avoid_: definition, model, math version

**Gradient theorem**:
The library's headline statement: at any input where every Op along the way is differentiable at its own inputs, a program's backward pass equals the derivative of its Spec.
_Avoid_: correctness proof, autodiff proof

**Kink**:
An input at which an Op's Spec has no derivative, such as zero for ReLU. The Gradient theorem says nothing about a program evaluated through a Kink.
_Avoid_: singularity, non-differentiable point

**Kink convention**:
The value an Op's backward rule returns at a Kink, such as zero for ReLU at zero. It is documented, not claimed to be a derivative.
_Avoid_: subgradient, default gradient

**Fast mode**:
The binary's default way of running, which promises a Faithful evaluation. It is what benchmarks measure.
_Avoid_: unchecked mode, release mode

**Certify mode**:
The way of running in which the binary also computes a Runtime bound and labels each token Certified or uncertified. It waits for verified derivatives.
_Avoid_: safe mode, verified mode, debug mode

**Certified token**:
A generated token whose lead over the runner-up is larger than the Error bound allows to be wrong, so the binary's choice is provably the one the Spec makes. A token without that margin is reported as uncertified, never silently passed off.
_Avoid_: verified token, safe token

**Error bound**:
A proved limit on how far one forward or backward call on the Reference path can stray from its Spec. It covers a single call, never a whole training run.
_Avoid_: tolerance, precision guarantee

**Faithful evaluation**:
A floating-point evaluation of a model in which every stage gives a result within its Stage tolerance of its Spec, applied to the inputs that the evaluation itself computed. Fast mode's tokens come from one.
_Avoid_: accurate run, correct rounding

**Stage tolerance**:
How far one stage of a Faithful evaluation may stray from its Spec on its own inputs: a few rounding units, times the sizes of the numbers that the stage combines.
_Avoid_: epsilon, error bound

**Static bound**:
An Error bound proved once, ahead of time, for every input within stated ranges. For a deep model it compounds layer by layer until it says nothing, so no claim of the GPT-2 binary rests on one.
_Avoid_: worst-case epsilon, a priori bound

**Runtime bound**:
An Error bound that the binary computes alongside each result, in a way proved sound, so that it is tight for the input at hand. Certified tokens rest on it.
_Avoid_: dynamic epsilon, certificate

**Axiom**:
A contract that is assumed rather than proved, such as the claim that an Accelerated path computes what its Op's Spec says.
_Avoid_: assumption, trusted contract

### Building blocks

**Program**:
A computation written in the library's own intermediate representation, made by tracing a Python or Rattle function. It is the unit that the Gradient theorem speaks about, whoever built it.
_Avoid_: graph, model, jaxpr, trace

**Op**:
A primitive operation, such as matmul or conv2d, that has a Spec, a Reference path and a backward rule. Programs are compositions of Ops.
_Avoid_: kernel, layer, primitive, function

**Reference path**:
The CPU implementation of an Op, in floating point, that is proved against the Op's Spec.
_Avoid_: CPU backend, fallback, slow path

**Accelerated path**:
The CUDA implementation of an Op. It is trusted rather than proved, and checked by testing against the Reference path.
_Avoid_: GPU backend, fast path, kernel
