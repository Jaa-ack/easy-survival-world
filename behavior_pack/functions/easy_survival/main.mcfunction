# 1. Ensure system scoreboards exist and run one-time world initialization
scoreboard objectives add es_sys dummy
scoreboard objectives add es_nether_timer dummy
scoreboard players add es_world_init es_sys 0
execute if score es_world_init es_sys matches 0 run function easy_survival/init

# 2. Apply 5 permanent buffs to newly joined living players (no auto starter items)
execute as @e[type=player,tag=!es_joined] run function easy_survival/on_join

# 2b. One-time v2.0.1 migration: strip legacy resistance & saturation if carried over from saved host state
execute as @e[type=player,tag=es_joined,tag=!es_v201_buffs] run function easy_survival/migrate_buffs

# 3. Detect player death & respawn using @a (all players) vs @e[type=player] (living only)
# Re-apply buffs on the exact tick a player respawns, without resetting regeneration every tick
execute as @e[type=player,tag=es_joined,scores={es_respawn=1}] run function easy_survival/on_respawn
scoreboard players set @a[tag=es_joined] es_respawn 1
scoreboard players set @e[type=player,tag=es_joined] es_respawn 0

# 4. Detect first REAL Nether arrival per player (below Nether bedrock roof Y=0..124!)
# Bedrock parks players at Y=128 during portal terrain loading; positioned ~ 62 ~ if entity @s[r=62]
# strictly enforces 0 <= Y <= 124 and waits 60 ticks (3 seconds) outside portal blocks before swapping.
execute as @e[type=player,tag=!es_nether_compasses] at @s in nether if entity @s[r=1] unless block ~ ~ ~ portal positioned ~ 62 ~ if entity @s[r=62] run scoreboard players add @s es_nether_timer 1
execute as @e[type=player,tag=!es_nether_compasses,scores={es_nether_timer=60..}] at @s in nether if entity @s[r=1] unless block ~ ~ ~ portal positioned ~ 62 ~ if entity @s[r=62] at @s run function easy_survival/on_enter_nether
