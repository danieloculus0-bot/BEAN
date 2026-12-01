# Shared speaker attribution

Core modules can import `bean.speaker_attribution.attribute` or call the
`attribute_speakers` runtime inbox command using recording_id, segments,
transcript and backend. The shared schema carries recording-local speaker IDs,
uncertainty, competing candidates, timestamps and backend provenance.
Reasoning, memory, relationship and evidence consumers should preserve this
envelope rather than treating transcript text or the inbox sender as a
verified speaker. Integration availability does not mean all existing
consumers have been migrated.

For actual local audio, pass an explicitly configured pyannote-compatible
pipeline into `diarize_audio`. No model is bundled or downloaded automatically.
The audio pipeline and the speech-to-text timestamp producer are host
responsibilities. No paid inference API is required by the Core contract.
Unknown and overlapping speakers stay unknown. Labels reset per recording;
cross-recording recognition, identity enrollment and live audio integration
are not implemented. Do not use a label as an authenticated identity or
automatically attach it to a person's durable memory.

CI checks the contract with synthetic segment fixtures and an injected fake
backend, not real acoustic recognition accuracy. An actual speech benchmark
with independently annotated recordings, overlap/noise testing and calibration
is required before making accuracy claims. The workflow runs on PRs, relevant
main pushes, manually and weekly after it is on the default branch.
