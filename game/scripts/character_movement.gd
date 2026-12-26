class_name CharacterMovement
extends RefCounted

## Pure rules for character movement states, body and gear weight, effort and
## stamina. The player controller, HUD and tests all read these same numbers.
##
## Body weight is estimated from the resolved body measures. Equipped gear adds
## its listed weight. More weight raises effort, speeds up stamina drain, slows
## movement and slows rest recovery. Idle rest refills stamina. A winded
## character must recover some stamina before sprinting again.

const STATE_IDLE := "idle"
const STATE_ACTIVE := "active"
const STATE_WINDED := "winded"
const GAIT_IDLE := "idle"
const GAIT_WALK := "walk"
const GAIT_RUN := "run"

const WALK_SPEED := 5.2
const RUN_SPEED := 7.2
const WALK_DRAIN_BASE := 1.5
const RUN_DRAIN_BASE := 8.5
const IDLE_RECOVERY_BASE := 8.0
const REFERENCE_BODY_WEIGHT_KG := 68.0
const EQUIPMENT_EFFORT_KG := 35.0
const RUN_MIN_STAMINA := 10.0
const STAMINA_RECOVER_EXIT := 0.25
const WINDED_SPEED_FACTOR := 0.68
const MAX_EQUIPMENT_WEIGHT_KG := 200.0
const BODY_DENSITY_KG_PER_M3 := 985.0
const MIN_BODY_WEIGHT_KG := 42.0
const MAX_BODY_WEIGHT_KG := 130.0

const ENDURANCE_BY_BUILD := {
	"lean": 0.94,
	"balanced": 1.0,
	"athletic": 1.14,
	"broad": 1.03,
	"soft": 0.88,
}

var body_weight_kg := REFERENCE_BODY_WEIGHT_KG
var equipment_weight_kg := 0.0
var endurance := 1.0
var stamina_max := 100.0
var stamina := 100.0
var state := STATE_IDLE
var gait := GAIT_IDLE
var effort_rate := 0.0
var walk_effort := WALK_DRAIN_BASE
var run_effort := RUN_DRAIN_BASE
var idle_recovery := IDLE_RECOVERY_BASE
var speed_factor := 1.0
var winded := false
var _configured := false


static func rules_for(profile, combat_seconds: float = 0.0, gear_weight_kg: float = 0.0) -> Dictionary:
	## Shared calculation used by configure() and by the game checks.
	var resolved := CharacterProfile.resolve(profile, combat_seconds)
	var clean_profile := CharacterProfile.sanitize(profile)
	var body_weight := estimate_body_weight_kg(resolved)
	var gear_weight := _sanitize_gear_weight(gear_weight_kg)
	var build_id := str(clean_profile["build"])
	var build_endurance := float(ENDURANCE_BY_BUILD.get(build_id, 1.0))
	var growth := CharacterProfile.combat_progress(combat_seconds) * float(CharacterProfile.BUILD_GROWTH.get(build_id, 1.0))
	var clean_endurance := build_endurance * (1.0 + 0.05 * growth)
	var max_stamina := 100.0 * clean_endurance
	var body_load := body_weight / REFERENCE_BODY_WEIGHT_KG
	var effort_load := clampf(body_load * (1.0 + gear_weight / EQUIPMENT_EFFORT_KG), 0.60, 2.80)
	var walk_cost := WALK_DRAIN_BASE * effort_load / clean_endurance
	var run_cost := RUN_DRAIN_BASE * effort_load / clean_endurance
	var recovery := IDLE_RECOVERY_BASE * clean_endurance / maxf(0.75, body_load * (1.0 + gear_weight / 60.0))
	var body_speed := clampf(1.0 - 0.14 * (body_load - 1.0), 0.72, 1.10)
	var gear_speed := clampf(1.0 - 0.014 * gear_weight, 0.70, 1.0)
	var endurance_speed := 0.96 + 0.04 * clean_endurance
	var move_factor := clampf(body_speed * gear_speed * endurance_speed, 0.58, 1.08)
	return {
		"body_weight_kg": body_weight,
		"equipment_weight_kg": gear_weight,
		"load_kg": body_weight + gear_weight,
		"endurance": clean_endurance,
		"stamina_max": max_stamina,
		"walk_effort": walk_cost,
		"run_effort": run_cost,
		"idle_recovery": clampf(recovery, 2.0, 14.0),
		"speed_factor": move_factor,
		"walk_speed": WALK_SPEED * move_factor,
		"run_speed": RUN_SPEED * move_factor,
	}


static func estimate_body_weight_kg(resolved: Dictionary) -> float:
	## A simple volume estimate from the same natural measures that build the
	## avatar. It keeps weight tied to look and muscle growth, with safe limits.
	var height := float(resolved.get("height", 1.76))
	var torso_length := float(resolved.get("torso_length", height * 0.292))
	var head_height := float(resolved.get("head_height", 0.245))
	var head_width := float(resolved.get("head_width", 0.158))
	var neck_height := float(resolved.get("neck_height", height * 0.030))
	var neck_radius := float(resolved.get("neck_radius", 0.054))
	var shoulder_width := float(resolved.get("shoulder_width", 0.44))
	var chest_width := float(resolved.get("chest_width", 0.33))
	var chest_depth := float(resolved.get("chest_depth", 0.20))
	var waist_width := float(resolved.get("waist_width", 0.29))
	var waist_depth := float(resolved.get("waist_depth", 0.18))
	var hip_width := float(resolved.get("hip_width", 0.31))
	var hip_depth := float(resolved.get("hip_depth", 0.20))
	var arm_length := float(resolved.get("arm_length", height * 0.43))
	var leg_length := float(resolved.get("leg_length", height * 0.535))
	var upper_arm := float(resolved.get("upper_arm_radius", 0.052))
	var forearm := float(resolved.get("forearm_radius", 0.043))
	var thigh := float(resolved.get("thigh_radius", 0.077))
	var calf := float(resolved.get("calf_radius", 0.052))

	var avg_width := (chest_width + waist_width + hip_width) / 3.0
	var avg_depth := (chest_depth + waist_depth + hip_depth) / 3.0
	var torso_volume := PI * 0.25 * avg_width * avg_depth * torso_length * 1.20
	# Shoulder breadth adds a small upper-torso cap over the waist/hip average.
	torso_volume += PI * 0.25 * maxf(0.0, shoulder_width - avg_width) * avg_depth * torso_length * 0.35
	var head_volume := PI / 6.0 * head_width * head_width * head_height
	var neck_volume := PI * neck_radius * neck_radius * neck_height
	var arm_volume := PI * (upper_arm * upper_arm * arm_length * 0.52 + forearm * forearm * arm_length * 0.40) * 2.0
	var leg_volume := PI * (thigh * thigh * leg_length * 0.53 + calf * calf * leg_length * 0.45) * 2.0
	var hands_feet_volume := 0.0030
	var volume := torso_volume + head_volume + neck_volume + arm_volume + leg_volume + hands_feet_volume
	var weight := volume * BODY_DENSITY_KG_PER_M3
	if not is_finite(weight):
		return REFERENCE_BODY_WEIGHT_KG
	return clampf(weight, MIN_BODY_WEIGHT_KG, MAX_BODY_WEIGHT_KG)


static func _sanitize_gear_weight(value: float) -> float:
	if not is_finite(value):
		return 0.0
	return clampf(value, 0.0, MAX_EQUIPMENT_WEIGHT_KG)


func configure(profile, combat_seconds: float = 0.0, gear_weight_kg: float = 0.0) -> void:
	var previous_ratio := 1.0
	if _configured and stamina_max > 0.0:
		previous_ratio = clampf(stamina / stamina_max, 0.0, 1.0)
	var rules := rules_for(profile, combat_seconds, gear_weight_kg)
	body_weight_kg = float(rules["body_weight_kg"])
	equipment_weight_kg = float(rules["equipment_weight_kg"])
	endurance = float(rules["endurance"])
	stamina_max = float(rules["stamina_max"])
	walk_effort = float(rules["walk_effort"])
	run_effort = float(rules["run_effort"])
	idle_recovery = float(rules["idle_recovery"])
	speed_factor = float(rules["speed_factor"])
	if _configured:
		stamina = clampf(stamina_max * previous_ratio, 0.0, stamina_max)
	else:
		stamina = stamina_max
		_configured = true
	if not winded:
		state = STATE_IDLE
		gait = GAIT_IDLE
		effort_rate = 0.0


func total_load_kg() -> float:
	return body_weight_kg + equipment_weight_kg


func stamina_percent() -> float:
	if stamina_max <= 0.0:
		return 0.0
	return clampf(stamina / stamina_max * 100.0, 0.0, 100.0)


func step(delta: float, moving: bool, sprint_requested: bool) -> void:
	## Updates gait, active/idle/winded state and stamina for one time step.
	var dt := maxf(0.0, delta) if is_finite(delta) else 0.0
	if winded and stamina >= stamina_max * STAMINA_RECOVER_EXIT:
		winded = false
	if not moving:
		gait = GAIT_IDLE
		effort_rate = 0.0
		stamina = minf(stamina_max, stamina + idle_recovery * dt)
		if winded and stamina >= stamina_max * STAMINA_RECOVER_EXIT:
			winded = false
		state = STATE_WINDED if winded else STATE_IDLE
		return
	if winded:
		gait = GAIT_WALK
		state = STATE_WINDED
		effort_rate = 0.0
		return
	if sprint_requested and stamina >= RUN_MIN_STAMINA:
		gait = GAIT_RUN
		state = STATE_ACTIVE
		effort_rate = run_effort
		stamina = maxf(0.0, stamina - run_effort * dt)
	else:
		gait = GAIT_WALK
		state = STATE_ACTIVE
		effort_rate = walk_effort
		stamina = maxf(0.0, stamina - walk_effort * dt)
	if stamina <= 0.0:
		winded = true
		gait = GAIT_WALK
		state = STATE_WINDED
		effort_rate = 0.0


func current_speed() -> float:
	if gait == GAIT_RUN:
		return RUN_SPEED * speed_factor
	if gait == GAIT_WALK:
		return WALK_SPEED * speed_factor * (WINDED_SPEED_FACTOR if winded else 1.0)
	return 0.0


func action_label() -> String:
	if state == STATE_WINDED:
		return "Winded"
	if gait == GAIT_RUN:
		return "Running"
	if gait == GAIT_WALK:
		return "Walking"
	return "Idle"


func status_text() -> String:
	## Short HUD line. Body weight and gear weight both feed effort and stamina.
	var percent := roundi(stamina_percent())
	var load_text := "Load %.1f kg (gear %.1f kg)" % [total_load_kg(), equipment_weight_kg]
	if state == STATE_WINDED:
		return "%s · Stamina %d%% · Rest to recover · %s" % [action_label(), percent, load_text]
	return "%s · Stamina %d%% · Effort %.1f/s · %s" % [action_label(), percent, effort_rate, load_text]
