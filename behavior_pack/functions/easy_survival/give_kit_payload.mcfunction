# Deliver enchanted Netherite armor, tools & shield via native loot table, plus golden apples, red bed & Overworld portal compass
loot give @s loot "easy_survival/starter_kit"
give @s golden_apple 16
give @s bed 1 14
execute if entity @s[tag=!es_nether_compasses] at @s run structure load "easy_survival:compass_ow_portal" ~ ~0.2 ~ 0_degrees none true false
execute if entity @s[tag=!es_nether_compasses] at @s run tp @e[type=item,r=1] @s
tag @s add es_kit_given
