extends Node3D

## Runtime owner for the generated world scene. Handles a small amount of
## ambient motion plus a short, balanced day and night cycle. The one
## directional light orbits as the sun by day and as cool moonlight at night,
## while sky, ambient and fog colours blend through dusk and dawn.
const CYCLE_SECONDS := 100.0
const DAY_SECONDS := 50.0
const DUSK_SECONDS := 6.0
const NIGHT_SECONDS := 38.0
const DAWN_SECONDS := 6.0
const DEFAULT_START_TIME := 18.0
const SUN_MAX_ELEVATION := 64.0
const MOON_MAX_ELEVATION := 48.0
const SUN_ENERGY := 1.25
const MOON_ENERGY := 0.42
const SUN_COLOR := Color(1.0, 0.8, 0.58)
const MOON_COLOR := Color(0.58, 0.72, 1.0)
const DAY_SKY_TOP := Color(0.16, 0.42, 0.78)
const DAY_SKY_HORIZON := Color(0.72, 0.82, 0.9)
const NIGHT_SKY_TOP := Color(0.012, 0.02, 0.065)
const NIGHT_SKY_HORIZON := Color(0.09, 0.12, 0.22)
const TWILIGHT_HORIZON := Color(0.95, 0.52, 0.28)
const DAY_GROUND_BOTTOM := Color(0.08, 0.12, 0.16)
const DAY_GROUND_HORIZON := Color(0.45, 0.52, 0.54)
const NIGHT_GROUND_BOTTOM := Color(0.008, 0.012, 0.025)
const NIGHT_GROUND_HORIZON := Color(0.045, 0.065, 0.13)
const DAY_AMBIENT := Color(0.52, 0.6, 0.72)
const NIGHT_AMBIENT := Color(0.14, 0.19, 0.34)
const DAY_AMBIENT_ENERGY := 0.72
const NIGHT_AMBIENT_ENERGY := 0.34
const DAY_FOG := Color(0.48, 0.58, 0.7)
const NIGHT_FOG := Color(0.035, 0.05, 0.105)
const DAY_FOG_DENSITY := 0.0055
const NIGHT_FOG_DENSITY := 0.009

@onready var world_environment: WorldEnvironment = get_node_or_null("WorldEnvironment")
@onready var sun_light: DirectionalLight3D = get_node_or_null("Sun")
@onready var orb: Node3D = get_node_or_null("Beacon/Orb")
@onready var orb_ring: Node3D = get_node_or_null("Beacon/OrbRing")
@onready var beacon_light: OmniLight3D = get_node_or_null("Beacon/BeaconLight")

var _time := 0.0
var _day_time := DEFAULT_START_TIME
var _orb_base_y := 1.85
var _environment: Environment = null
var _sky_mat: ProceduralSkyMaterial = null


func _ready() -> void:
	add_to_group("world")
	if orb != null:
		_orb_base_y = orb.position.y
	if world_environment != null:
		_environment = world_environment.environment
		if _environment != null and _environment.sky != null:
			var sky_material := _environment.sky.sky_material
			if sky_material is ProceduralSkyMaterial:
				_sky_mat = sky_material
	_apply_day_night()


func _process(delta: float) -> void:
	_time += delta
	if orb != null:
		orb.rotate_y(delta * 0.45)
		orb.position.y = _orb_base_y + sin(_time * 1.3) * 0.08
	if orb_ring != null:
		orb_ring.rotate_z(delta * 0.35)
	if beacon_light != null:
		beacon_light.light_energy = 1.35 + sin(_time * 1.7) * 0.12
	advance_cycle(delta)


func cycle_time() -> float:
	return _day_time


func set_cycle_time(seconds: float) -> void:
	_day_time = wrapf(seconds, 0.0, CYCLE_SECONDS)
	_apply_day_night()


func advance_cycle(seconds: float) -> void:
	_day_time = wrapf(_day_time + seconds, 0.0, CYCLE_SECONDS)
	_apply_day_night()


func day_phase_name() -> String:
	if _day_time < DAY_SECONDS:
		return "day"
	var phase_time := _day_time - DAY_SECONDS
	if phase_time < DUSK_SECONDS:
		return "dusk"
	phase_time -= DUSK_SECONDS
	if phase_time < NIGHT_SECONDS:
		return "night"
	return "dawn"


func daylight_amount() -> float:
	if _day_time < DAY_SECONDS:
		return 1.0
	var phase_time := _day_time - DAY_SECONDS
	if phase_time < DUSK_SECONDS:
		return 1.0 - _smooth01(phase_time / DUSK_SECONDS)
	phase_time -= DUSK_SECONDS
	if phase_time < NIGHT_SECONDS:
		return 0.0
	phase_time -= NIGHT_SECONDS
	return _smooth01(phase_time / DAWN_SECONDS)


func _apply_day_night() -> void:
	var daylight := daylight_amount()
	var twilight := clampf(1.0 - absf(daylight * 2.0 - 1.0), 0.0, 1.0)
	twilight = twilight * twilight
	if sun_light != null:
		var use_sun := daylight >= 0.5
		var body_progress := _sun_progress() if use_sun else _moon_progress()
		var max_elevation := SUN_MAX_ELEVATION if use_sun else MOON_MAX_ELEVATION
		var elevation := sin(body_progress * PI) * max_elevation
		var azimuth := lerpf(-110.0, 110.0, body_progress)
		sun_light.rotation_degrees = Vector3(-elevation, azimuth, 0.0)
		var horizon_dip := smoothstep(0.0, 0.22, absf(daylight - 0.5))
		sun_light.light_energy = lerpf(MOON_ENERGY, SUN_ENERGY, daylight) * horizon_dip
		sun_light.light_color = MOON_COLOR.lerp(SUN_COLOR, daylight)
		sun_light.light_specular = lerpf(0.35, 0.6, daylight)
	if _sky_mat != null:
		var sky_top := NIGHT_SKY_TOP.lerp(DAY_SKY_TOP, daylight).lerp(TWILIGHT_HORIZON, twilight * 0.22)
		var sky_horizon := NIGHT_SKY_HORIZON.lerp(DAY_SKY_HORIZON, daylight).lerp(TWILIGHT_HORIZON, twilight * 0.58)
		_sky_mat.sky_top_color = sky_top
		_sky_mat.sky_horizon_color = sky_horizon
		_sky_mat.ground_bottom_color = NIGHT_GROUND_BOTTOM.lerp(DAY_GROUND_BOTTOM, daylight)
		_sky_mat.ground_horizon_color = NIGHT_GROUND_HORIZON.lerp(DAY_GROUND_HORIZON, daylight).lerp(TWILIGHT_HORIZON, twilight * 0.32)
		_sky_mat.sun_angle_max = lerpf(4.5, 10.0, daylight)
		_sky_mat.sun_curve = lerpf(0.05, 0.08, daylight)
	if _environment != null:
		_environment.ambient_light_color = NIGHT_AMBIENT.lerp(DAY_AMBIENT, daylight)
		_environment.ambient_light_energy = lerpf(NIGHT_AMBIENT_ENERGY, DAY_AMBIENT_ENERGY, daylight)
		_environment.fog_light_color = NIGHT_FOG.lerp(DAY_FOG, daylight).lerp(TWILIGHT_HORIZON, twilight * 0.24)
		_environment.fog_density = lerpf(NIGHT_FOG_DENSITY, DAY_FOG_DENSITY, daylight)
		_environment.tonemap_exposure = lerpf(1.0, 1.05, daylight)


func _sun_progress() -> float:
	var sun_duration := DAWN_SECONDS + DAY_SECONDS + DUSK_SECONDS
	var since_dawn := wrapf(_day_time - (CYCLE_SECONDS - DAWN_SECONDS), 0.0, CYCLE_SECONDS)
	return clampf(since_dawn / sun_duration, 0.0, 1.0)


func _moon_progress() -> float:
	var moon_duration := DUSK_SECONDS + NIGHT_SECONDS + DAWN_SECONDS
	var since_dusk := wrapf(_day_time - DAY_SECONDS, 0.0, CYCLE_SECONDS)
	return clampf(since_dusk / moon_duration, 0.0, 1.0)


func _smooth01(value: float) -> float:
	var x := clampf(value, 0.0, 1.0)
	return x * x * (3.0 - 2.0 * x)
