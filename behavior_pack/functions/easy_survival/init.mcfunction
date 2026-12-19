# One-time world setup (keeps default mobGriefing and does not mute command outputs)
scoreboard objectives add es_respawn dummy
scoreboard objectives add es_nether_timer dummy
difficulty easy
gamerule keepinventory true
gamerule showcoordinates true
gamerule playerssleepingpercentage 1
gamerule pvp true
scoreboard players set es_world_init es_sys 1
