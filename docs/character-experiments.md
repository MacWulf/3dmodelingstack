# Character experiments on the target Windows laptop

The GPU was an RTX 4080 Laptop with 12,282 MiB of VRAM, of which 9,684 MiB were free at initial inventory. Windows Blender 5.2.3 and Godot 4.7.2 ran locally. The installed ComfyUI contained the TRELLIS.2 INT8 network, shape and texture VAEs, DINOv3 encoder and BiRefNet. No local text-to-image checkpoint or listening vision service was found in the inspected installation. No cloud generations were submitted.

## Librarian

The experiment reused the existing high-resolution textured export and the separate raw 2,836,750-triangle shape. No new librarian inference was done. The two comparison GLBs were the delivered 14,985- and 7,473-triangle files. The same renderer, BVH diagnostic and source-aligned silhouette projections were used across all models.

| Variant | Triangles | Boundary edges | Non-manifold edges excluding boundary | Potential intersection pairs | Minimum four-view silhouette overlap |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier 14,985 | 14,985 | 37 | 748 | 4 | 97.2% |
| Earlier 7,473 | 7,473 | 62 | 751 | 103 | 97.5% |
| Solid plus voxel, initial | 14,984 | 0 | 0 | 101 | 96.6% |
| Local cleanup | 14,984 | 0 | 0 | 8 | 96.6% |
| Second local pass | 14,984 | 0 | 0 | 2 | 96.6% |
| Final bounded intersection correction | 14,984 | 0 | 0 | 0 | 96.6% |
| Adaptive voxel alternative | 14,982 | 54 | 0 | 325 | 95.3% |

The selected local iteration results from a 0.0025 relative voxel size, two mild passes of Blender’s Smooth modifier, local smoothing and bounded face-normal movement. The last two intersection candidates were localized to the face. Moving only involved vertices by at most 0.2% of the mesh extent removed both without changing triangle count or measured silhouette overlap. The broad voxel alternative missed the triangle and silhouette targets. QuadriFlow rejected its input. Direct decimation could not meet the triangle target. The earlier 14,985 model remains closer in silhouette, and the 7,473 model is the smallest of the three. The new candidate improves topology and retains silhouette details such as the tied hair and fingers. Color speckling is still visible around the face and blouse.

The full four-candidate run took 107 seconds of stage work. Its selected bake reached 98.38% of sampled UV triangle centers before hole filling and 98.43% after. The isolated-pixel filter changed 1,589 Base Color texels. The count measures the operation rather than a visual accuracy score. The source and historic outputs do not have equivalent coverage maps.

The distance-based skin before the final correction had 37.9% 95th-percentile Run edge strain and 518 edges above 75% strain at peak. Heat weighting lowered strain but left 25 vertices without weights. Applying the distance solver at those vertices produced a fully weighted 19-bone GLB with no vertices over four influences, 29.8% Run strain and 274 severely strained edges. Walk measured 16.1% and 88 severely strained edges. Godot imported the candidate and advanced all three clips, with movement verified on the skeleton. The final candidate passed the mechanical gates. Its Run poses still visibly distort areas around the shoulders and skirt. It remains a test asset pending production-quality visual repair.

## Other humanoids

| Case | Source | Candidate triangles | Boundary / non-manifold / intersections | Minimum silhouette overlap | Peak 95th-percentile Run strain |
| --- | --- | ---: | --- | ---: | ---: |
| Stocky mechanic | Original procedural Blender fixture | 6,500 | 0 / 0 / 0 | 99.6% | 32.2% |
| Tall courier | Original procedural Blender fixture | 6,500 | 0 / 0 / 0 | 99.7% | 24.6% |
| Generated tall courier | Real local TRELLIS.2 INT8 at 512, using the courier reference | 15,000 | 0 / 0 / 0 | 98.5% | 27.5% |

The 512 inference used a 50,000-triangle textured projection source and retained its full raw geometry. Processing the generated source produced one intersection in the first candidate and no detected intersections in the selected cleanup. The avatar retained the broad shape and purple workwear, but its face remained featureless and its pant colors shifted. The application-level technical gates passed for all three selected test humanoids. The poses were evaluated as diagnostic motion. The 1024 no-decimation courier run saved raw geometry before its UV pack became the bottleneck. That run was stopped after the 512 variant demonstrated the complete local image-to-game-engine path.

Public repository changes contain source code and measurements. Test assets and comparison images are delivered privately.
