# AngelSlim Hy4.1 template fixture

`angelslim-template.jinja` is the `gguf.chat_template` returned by the public
Hugging Face model metadata API for `AngelSlim/Hy4.1-flash-GGUF` revision
`6e4532ba75ed34cb38480222dc72836f37a4693e`. SHA-256:
`09a8ba8fb355300da43229ff491a47d64c98dcfd79eb5881b3c88738953c7b51`.
It is used as a synthetic test fixture, not as a required runtime override:
the adapter reads the template embedded in the selected GGUF. Model weights
and the model's vocabulary are not included.
