# Test photos

The evaluation set (45 files, ~132 MB) is not stored in Git. Expected decisions for every
photo are in [`eval/labels.csv`](../eval/labels.csv).

## Contents

- 34 photos from [Unsplash](https://unsplash.com) (free to use under the Unsplash License):
  fine-dining dishes, drinks, interiors and chefs, plus deliberate off-brand photos (burger, donuts,
  dim sum, crowded casual scenes) and 3 non-restaurant photos (landscapes).
- `test.jpg`: an exact copy of `jason-leung-poI7DelFiVA-unsplash.jpg` (duplicate-detection test).
- 10 AI-generated images (`Gemini_Generated_Image_*.jpeg`, 736-832 px): low-resolution edge cases.

## Recreate the set

Download each photo from Unsplash (the ID is in the file name) and save it under the same name:

| File | Source |
|---|---|
| `adrien-olichon-ZgREXhl8ER0-unsplash.jpg` | https://unsplash.com/photos/ZgREXhl8ER0 |
| `alexandru-bogdan-ghita-UeYkqQh4PoI-unsplash.jpg` | https://unsplash.com/photos/UeYkqQh4PoI |
| `american-heritage-chocolate-vdx5hPQhXFk-unsplash.jpg` | https://unsplash.com/photos/vdx5hPQhXFk |
| `casey-lee-awj7sRviVXo-unsplash.jpg` | https://unsplash.com/photos/awj7sRviVXo |
| `diana-diaz-QpE1iJ_usPc-unsplash.jpg` | https://unsplash.com/photos/QpE1iJ_usPc |
| `dinesh-ramaswamy-p-sEkj6-hAM-unsplash.jpg` | https://unsplash.com/photos/p-sEkj6-hAM |
| `dmytro-vynohradov-Q3NB2bBslUQ-unsplash.jpg` | https://unsplash.com/photos/Q3NB2bBslUQ |
| `elevate-iv6yNy7oBqQ-unsplash.jpg` | https://unsplash.com/photos/iv6yNy7oBqQ |
| `engin-akyurt-vUlsoVpTbZs-unsplash.jpg` | https://unsplash.com/photos/vUlsoVpTbZs |
| `georgi-kalaydzhiev--OtDccXrn6U-unsplash.jpg` | https://unsplash.com/photos/-OtDccXrn6U |
| `guillermo-velarde-AubtAb6RsKs-unsplash.jpg` | https://unsplash.com/photos/AubtAb6RsKs |
| `hybrid-storytellers-ZIVhgpw_82M-unsplash.jpg` | https://unsplash.com/photos/ZIVhgpw_82M |
| `jacob-thomas-6jHpcBPw7i8-unsplash.jpg` | https://unsplash.com/photos/6jHpcBPw7i8 |
| `jason-leung-poI7DelFiVA-unsplash.jpg` | https://unsplash.com/photos/poI7DelFiVA |
| `jay-wennington-N_Y88TWmGwA-unsplash.jpg` | https://unsplash.com/photos/N_Y88TWmGwA |
| `jenn-kosar-jrWoDRmhwRY-unsplash.jpg` | https://unsplash.com/photos/jrWoDRmhwRY |
| `julie-bounseng-ha_PIsXPbcY-unsplash.jpg` | https://unsplash.com/photos/ha_PIsXPbcY |
| `k8-sWEpcc0Rm0U-unsplash.jpg` | https://unsplash.com/photos/sWEpcc0Rm0U |
| `kobby-mendez-q54Oxq44MZs-unsplash.jpg` | https://unsplash.com/photos/q54Oxq44MZs |
| `louis-hansel--9CjvlbUGhY-unsplash.jpg` | https://unsplash.com/photos/-9CjvlbUGhY |
| `louis-hansel-rheOvfxOlOA-unsplash.jpg` | https://unsplash.com/photos/rheOvfxOlOA |
| `max-bohme-FdjHeOj8aw4-unsplash.jpg` | https://unsplash.com/photos/FdjHeOj8aw4 |
| `max-bohme-R2JSUAowPF0-unsplash.jpg` | https://unsplash.com/photos/R2JSUAowPF0 |
| `nate-johnston-ozHMc88WgcI-unsplash.jpg` | https://unsplash.com/photos/ozHMc88WgcI |
| `nils-stahl-BCkLxilDvJU-unsplash.jpg` | https://unsplash.com/photos/BCkLxilDvJU |
| `no-revisions-gA81ZTsql68-unsplash.jpg` | https://unsplash.com/photos/gA81ZTsql68 |
| `pablo-merchan-montes-Orz90t6o0e4-unsplash.jpg` | https://unsplash.com/photos/Orz90t6o0e4 |
| `petr-sevcovic-e5Q5vWO55uU-unsplash.jpg` | https://unsplash.com/photos/e5Q5vWO55uU |
| `priscilla-du-preez-W3SEyZODn8U-unsplash.jpg` | https://unsplash.com/photos/W3SEyZODn8U |
| `redcharlie-t-7KEq9M0b0-unsplash.jpg` | https://unsplash.com/photos/t-7KEq9M0b0 |
| `ronan-PCE0T5i4pDI-unsplash.jpg` | https://unsplash.com/photos/PCE0T5i4pDI |
| `s-o-c-i-a-l-c-u-t-32kl7FPz2Gc-unsplash.jpg` | https://unsplash.com/photos/32kl7FPz2Gc |
| `thierry-lemaitre-9tKET3iOYAM-unsplash.jpg` | https://unsplash.com/photos/9tKET3iOYAM |
| `vinn-koonyosying-vBOxsZrfiCw-unsplash.jpg` | https://unsplash.com/photos/vBOxsZrfiCw |
