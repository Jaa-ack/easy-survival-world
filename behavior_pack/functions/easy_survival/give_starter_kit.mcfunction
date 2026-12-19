# Host one-time command: give full enchanted Netherite kit to all online players, then stop permanently
scoreboard objectives add es_sys dummy
scoreboard players add es_kit_done es_sys 0
execute if score es_kit_done es_sys matches 1 run function easy_survival/give_kit_already_done
execute if score es_kit_done es_sys matches 0 run function easy_survival/give_kit_run
