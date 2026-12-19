# One-time v2.0.1 buff migration: strip legacy resistance & saturation and ensure exact 5 buffs
effect @s resistance 0
effect @s saturation 0
function easy_survival/apply_buffs
tag @s add es_v201_buffs
