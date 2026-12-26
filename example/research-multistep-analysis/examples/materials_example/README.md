# Synthetic materials-interface example

This fixture demonstrates the current `materials` mapping (data + dictionary + task) and the current top-style `output_contract` fields. It uses the same 24-row synthetic greenhouse data as `examples/min_example`, not an official case and not a prepared answer.

Run from the package root:

```bash
python3 -B scripts/run_multistep.py --case examples/materials_example/input/case.json --task examples/materials_example/input/materials/task.md --out /tmp/multistep-materials-example
```
