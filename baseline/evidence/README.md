# Recorded evidence

- `cyclops-08-check.json` and `penguin-08-check.json`: original part fingerprints, final triangle counts and embedded texture maps, for traceability. On a new GPU check structure and visuals, not necessarily byte-identical hashes.
- `rig-ab-metrics.json`: isolation test, same ActionForge skeleton and Walk Loop with only the skin weights replaced. Do not mistake it for native UniRig.
- `native-walk-metrics.json`: independent skeleton + weights + merge on the same initial mesh; Blender retargeted the same walk. Different rigs/mappings make this a delivered-asset comparison. The native UniRig candidate had smoother lapels, ActionForge had less wing strain; neither delivered final-quality sleeve movement.
- `portable-animated-fixture.json`: serializable GLB audit from the checked-in wrapper, freshly rigged from the already assembled fixture and retargeted with only the checked-in motion JSON. 13,490 triangles, two textured and skinned primitives, one skin, one clip. No browser or earlier animation-rig output required at replay time.
- The historic original rendering used cached weights on PowerWolf; the above is not proof of a brand-new machine and all URLs successfully downloading every dependency from scratch.
- Visual proof: [assembled penguin](pingvin-osszeillesztve.png), [assembled cyclops](cyclops-assembled.png), [independent rig comparison](pingvin-ket-onallo-rig.png).
