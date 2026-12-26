class_name CharacterProfile
extends RefCounted

## One pure source for character looks, natural body proportions and combat
## growth. The menu, avatar builder, save state and tests all use these rules.
##
## Selections are bounded option lists, not free sliders. Six presets give a
## quick start, and each feature can be changed to make a unique character.
## Combat growth only adds a little muscle width. It never changes the face,
## height or limb length. Women add no waist or hip width; men add only a very
## small amount. Growth always stops at a fixed cap.

const COMBAT_HOURS_CAP := 300.0
const FEMALE_GROWTH_SCALE := 0.5

const FIELDS := [
	"sex", "eyes", "eye_color", "brows", "mouth", "cheeks", "jaw",
	"head_width", "head_height", "build", "leg_length", "leg_shape",
	"arm_width", "arm_shape", "skin", "hair", "hair_color",
]

const OPTIONS := {
	"sex": {"male": "Male", "female": "Female"},
	"eyes": {"almond": "Almond", "round": "Round", "narrow": "Narrow", "soft": "Soft"},
	"eye_color": {"dark": "Dark", "brown": "Brown", "green": "Green", "blue": "Blue", "grey": "Grey"},
	"brows": {"straight": "Straight", "arch": "Soft arch", "bold": "Bold", "thin": "Thin"},
	"mouth": {"neutral": "Neutral", "full": "Full", "thin": "Thin", "wide": "Wide"},
	"cheeks": {"soft": "Soft", "lean": "Lean", "full": "Full", "high": "High"},
	"jaw": {"soft": "Soft", "oval": "Oval", "square": "Square", "tapered": "Tapered"},
	"head_width": {"narrow": "Narrow", "balanced": "Balanced", "broad": "Broad"},
	"head_height": {"short": "Short", "balanced": "Balanced", "tall": "Tall"},
	"build": {"lean": "Lean", "balanced": "Balanced", "athletic": "Athletic", "broad": "Broad", "soft": "Soft"},
	"leg_length": {"short": "Short", "balanced": "Balanced", "long": "Long"},
	"leg_shape": {"slender": "Slender", "athletic": "Athletic", "sturdy": "Sturdy"},
	"arm_width": {"slim": "Slim", "balanced": "Balanced", "strong": "Strong"},
	"arm_shape": {"straight": "Straight", "tapered": "Tapered", "muscular": "Muscular"},
	"skin": {"porcelain": "Porcelain", "light": "Light", "warm": "Warm", "tan": "Tan", "brown": "Brown", "deep": "Deep"},
	"hair": {"crop": "Crop", "short": "Short", "bob": "Bob", "tied": "Tied back", "long": "Long"},
	"hair_color": {"black": "Black", "brown": "Brown", "auburn": "Auburn", "sand": "Sand", "silver": "Silver"},
}

const DEFAULTS := {
	"sex": "male",
	"eyes": "almond",
	"eye_color": "dark",
	"brows": "straight",
	"mouth": "neutral",
	"cheeks": "soft",
	"jaw": "oval",
	"head_width": "balanced",
	"head_height": "balanced",
	"build": "balanced",
	"leg_length": "balanced",
	"leg_shape": "athletic",
	"arm_width": "balanced",
	"arm_shape": "tapered",
	"skin": "warm",
	"hair": "crop",
	"hair_color": "brown",
}

const PRESETS := [
	{
		"id": "plaza_local",
		"name": "Plaza Local",
		"profile": {
			"sex": "male", "eyes": "almond", "eye_color": "brown", "brows": "straight",
			"mouth": "neutral", "cheeks": "soft", "jaw": "oval",
			"head_width": "balanced", "head_height": "balanced",
			"build": "balanced", "leg_length": "balanced", "leg_shape": "athletic",
			"arm_width": "balanced", "arm_shape": "tapered",
			"skin": "warm", "hair": "crop", "hair_color": "brown",
		},
	},
	{
		"id": "garden_keeper",
		"name": "Garden Keeper",
		"profile": {
			"sex": "female", "eyes": "soft", "eye_color": "green", "brows": "arch",
			"mouth": "full", "cheeks": "high", "jaw": "tapered",
			"head_width": "balanced", "head_height": "balanced",
			"build": "athletic", "leg_length": "long", "leg_shape": "athletic",
			"arm_width": "balanced", "arm_shape": "tapered",
			"skin": "brown", "hair": "tied", "hair_color": "black",
		},
	},
	{
		"id": "night_courier",
		"name": "Night Courier",
		"profile": {
			"sex": "female", "eyes": "narrow", "eye_color": "grey", "brows": "bold",
			"mouth": "thin", "cheeks": "lean", "jaw": "oval",
			"head_width": "narrow", "head_height": "tall",
			"build": "lean", "leg_length": "long", "leg_shape": "slender",
			"arm_width": "slim", "arm_shape": "straight",
			"skin": "tan", "hair": "bob", "hair_color": "auburn",
		},
	},
	{
		"id": "gate_warden",
		"name": "Gate Warden",
		"profile": {
			"sex": "male", "eyes": "narrow", "eye_color": "dark", "brows": "bold",
			"mouth": "neutral", "cheeks": "lean", "jaw": "square",
			"head_width": "broad", "head_height": "balanced",
			"build": "broad", "leg_length": "balanced", "leg_shape": "sturdy",
			"arm_width": "strong", "arm_shape": "muscular",
			"skin": "deep", "hair": "crop", "hair_color": "black",
		},
	},
	{
		"id": "dawn_scholar",
		"name": "Dawn Scholar",
		"profile": {
			"sex": "male", "eyes": "almond", "eye_color": "blue", "brows": "thin",
			"mouth": "neutral", "cheeks": "high", "jaw": "tapered",
			"head_width": "balanced", "head_height": "tall",
			"build": "lean", "leg_length": "balanced", "leg_shape": "slender",
			"arm_width": "slim", "arm_shape": "tapered",
			"skin": "porcelain", "hair": "short", "hair_color": "sand",
		},
	},
	{
		"id": "market_artisan",
		"name": "Market Artisan",
		"profile": {
			"sex": "female", "eyes": "round", "eye_color": "brown", "brows": "arch",
			"mouth": "wide", "cheeks": "full", "jaw": "soft",
			"head_width": "balanced", "head_height": "short",
			"build": "soft", "leg_length": "short", "leg_shape": "sturdy",
			"arm_width": "balanced", "arm_shape": "straight",
			"skin": "light", "hair": "long", "hair_color": "brown",
		},
	},
]

const SEX_BASE := {
	"male": {
		"height": 1.76, "head_height": 0.245, "head_width": 0.158,
		"shoulder_width": 0.44, "chest_width": 0.33, "chest_depth": 0.20,
		"waist_width": 0.29, "waist_depth": 0.18, "hip_width": 0.31,
		"hip_depth": 0.20, "neck_radius": 0.054,
		"upper_arm_radius": 0.052, "forearm_radius": 0.043,
		"thigh_radius": 0.077, "calf_radius": 0.052,
		"hip_factor": 0.535, "arm_factor": 0.43,
	},
	"female": {
		"height": 1.63, "head_height": 0.230, "head_width": 0.148,
		"shoulder_width": 0.365, "chest_width": 0.295, "chest_depth": 0.185,
		"waist_width": 0.242, "waist_depth": 0.158, "hip_width": 0.335,
		"hip_depth": 0.205, "neck_radius": 0.047,
		"upper_arm_radius": 0.043, "forearm_radius": 0.036,
		"thigh_radius": 0.075, "calf_radius": 0.048,
		"hip_factor": 0.540, "arm_factor": 0.42,
	},
}

const BUILD := {
	"lean": {"shoulder": 0.93, "chest": 0.91, "waist": 0.86, "hip": 0.93, "arm": 0.92, "leg": 0.93, "neck": 0.95, "depth": 0.95},
	"balanced": {"shoulder": 1.0, "chest": 1.0, "waist": 1.0, "hip": 1.0, "arm": 1.0, "leg": 1.0, "neck": 1.0, "depth": 1.0},
	"athletic": {"shoulder": 1.08, "chest": 1.07, "waist": 0.93, "hip": 0.99, "arm": 1.08, "leg": 1.06, "neck": 1.03, "depth": 1.02},
	"broad": {"shoulder": 1.14, "chest": 1.10, "waist": 1.04, "hip": 1.03, "arm": 1.11, "leg": 1.08, "neck": 1.08, "depth": 1.06},
	"soft": {"shoulder": 1.02, "chest": 1.05, "waist": 1.14, "hip": 1.12, "arm": 1.03, "leg": 1.03, "neck": 1.0, "depth": 1.05},
}

const BUILD_GROWTH := {
	"lean": 0.75, "balanced": 0.90, "athletic": 1.0, "broad": 1.0, "soft": 0.80,
}

const HEAD_WIDTH := {"narrow": 0.93, "balanced": 1.0, "broad": 1.07}
const HEAD_HEIGHT := {"short": 0.94, "balanced": 1.0, "tall": 1.06}
const LEG_HEIGHT_SHIFT := {"short": -0.035, "balanced": 0.0, "long": 0.035}
const HEAD_HEIGHT_SHIFT := {"short": -0.008, "balanced": 0.0, "tall": 0.008}
const LEG_LENGTH := {"short": 0.97, "balanced": 1.0, "long": 1.03}
const LEG_SHAPE := {
	"slender": {"thigh": 0.88, "calf": 0.88},
	"athletic": {"thigh": 1.04, "calf": 1.08},
	"sturdy": {"thigh": 1.14, "calf": 1.12},
}
const ARM_WIDTH := {"slim": 0.86, "balanced": 1.0, "strong": 1.14}
const ARM_SHAPE := {
	"straight": {"upper": 1.0, "forearm": 1.0},
	"tapered": {"upper": 1.04, "forearm": 0.88},
	"muscular": {"upper": 1.10, "forearm": 0.96},
}
const EYE_SHAPE := {
	"almond": {"width": 0.18, "height": 0.075},
	"round": {"width": 0.15, "height": 0.105},
	"narrow": {"width": 0.19, "height": 0.055},
	"soft": {"width": 0.16, "height": 0.090},
}
const BROW_SHAPE := {
	"straight": {"height": 0.034, "tilt": 0.0, "width": 0.20},
	"arch": {"height": 0.032, "tilt": 0.12, "width": 0.20},
	"bold": {"height": 0.050, "tilt": 0.0, "width": 0.22},
	"thin": {"height": 0.022, "tilt": 0.05, "width": 0.19},
}
const MOUTH_SHAPE := {
	"neutral": {"width": 0.20, "height": 0.035},
	"full": {"width": 0.22, "height": 0.060},
	"thin": {"width": 0.18, "height": 0.022},
	"wide": {"width": 0.28, "height": 0.035},
}
const CHEEK_SHAPE := {
	"soft": {"width": 0.18, "height": 0.15, "depth": 0.10, "lift": 0.0},
	"lean": {"width": 0.13, "height": 0.11, "depth": 0.06, "lift": 0.0},
	"full": {"width": 0.22, "height": 0.18, "depth": 0.12, "lift": -0.01},
	"high": {"width": 0.17, "height": 0.13, "depth": 0.09, "lift": 0.045},
}
const JAW_SHAPE := {
	"soft": {"width": 0.82, "depth": 0.86, "drop": 0.29},
	"oval": {"width": 0.88, "depth": 0.92, "drop": 0.31},
	"square": {"width": 0.97, "depth": 1.00, "drop": 0.27},
	"tapered": {"width": 0.74, "depth": 0.90, "drop": 0.34},
}


static func default_profile() -> Dictionary:
	return sanitize(DEFAULTS)


static func sanitize(profile) -> Dictionary:
	## Keeps only known option values. Bad or missing fields fall back safely.
	var clean: Dictionary = {}
	for field in FIELDS:
		var fallback := str(DEFAULTS[field])
		var value := fallback
		if profile is Dictionary and profile.has(field):
			value = str(profile[field])
		if not OPTIONS[field].has(value):
			value = fallback
		clean[field] = value
	return clean


static func preset_profile(preset_id: String) -> Dictionary:
	for preset in PRESETS:
		if str(preset["id"]) == preset_id:
			return sanitize(preset["profile"])
	return default_profile()


static func preset_names() -> Array:
	var names: Array = []
	for preset in PRESETS:
		names.append(str(preset["name"]))
	return names


static func preset_id_for(profile) -> String:
	var clean := sanitize(profile)
	for preset in PRESETS:
		if sanitize(preset["profile"]) == clean:
			return str(preset["id"])
	return ""


static func random_profile(seed_value: int = -1) -> Dictionary:
	var rng := RandomNumberGenerator.new()
	if seed_value >= 0:
		rng.seed = seed_value
	else:
		rng.randomize()
	var picked: Dictionary = {}
	for field in FIELDS:
		var keys: Array = OPTIONS[field].keys()
		keys.sort()
		picked[field] = keys[rng.randi_range(0, keys.size() - 1)]
	return sanitize(picked)


static func combat_progress(combat_seconds: float) -> float:
	if not is_finite(combat_seconds):
		return 0.0
	return clampf(combat_seconds / (COMBAT_HOURS_CAP * 3600.0), 0.0, 1.0)


static func resolve(profile, combat_seconds: float = 0.0) -> Dictionary:
	## Turns one selection plus earned combat time into natural body measures.
	var clean := sanitize(profile)
	var sex := str(clean["sex"])
	var is_male := sex == "male"
	var base: Dictionary = SEX_BASE[sex]
	var build_id := str(clean["build"])
	var build: Dictionary = BUILD[build_id]
	var arm_cfg: Dictionary = ARM_SHAPE[str(clean["arm_shape"])]
	var leg_cfg: Dictionary = LEG_SHAPE[str(clean["leg_shape"])]

	var height := float(base["height"]) + float(LEG_HEIGHT_SHIFT[str(clean["leg_length"])]) + float(HEAD_HEIGHT_SHIFT[str(clean["head_height"])])
	var head_height := float(base["head_height"]) * float(HEAD_HEIGHT[str(clean["head_height"])])
	var head_width := float(base["head_width"]) * float(HEAD_WIDTH[str(clean["head_width"])])
	var neck_height := height * 0.030
	var neck_radius := float(base["neck_radius"]) * float(build["neck"])
	var torso_length := height * 0.292
	var leg_length := height * float(base["hip_factor"]) * float(LEG_LENGTH[str(clean["leg_length"])])
	var arm_length := height * float(base["arm_factor"])

	var shoulder := float(base["shoulder_width"]) * float(build["shoulder"])
	var chest := float(base["chest_width"]) * float(build["chest"])
	var waist := float(base["waist_width"]) * float(build["waist"])
	var hip := float(base["hip_width"]) * float(build["hip"])
	var chest_depth := float(base["chest_depth"]) * float(build["depth"])
	var waist_depth := float(base["waist_depth"]) * float(build["depth"])
	var hip_depth := float(base["hip_depth"]) * float(build["depth"])

	var arm_width := float(ARM_WIDTH[str(clean["arm_width"])])
	var leg_shape := str(clean["leg_shape"])
	var upper_arm := float(base["upper_arm_radius"]) * float(build["arm"]) * arm_width * float(arm_cfg["upper"])
	var forearm := float(base["forearm_radius"]) * float(build["arm"]) * arm_width * float(arm_cfg["forearm"])
	var thigh := float(base["thigh_radius"]) * float(build["leg"]) * float(leg_cfg["thigh"])
	var calf := float(base["calf_radius"]) * float(build["leg"]) * float(leg_cfg["calf"])

	# Combat growth: bounded muscle width only. Face, height, length and the
	# hip/wrist frame stay fixed. Women get half the growth of men.
	var progress := combat_progress(combat_seconds)
	var growth := progress * float(BUILD_GROWTH[build_id]) * (1.0 if is_male else FEMALE_GROWTH_SCALE)
	if is_male:
		shoulder *= 1.0 + 0.060 * growth
		chest *= 1.0 + 0.080 * growth
		waist *= 1.0 + 0.010 * growth
		hip *= 1.0 + 0.015 * growth
		upper_arm *= 1.0 + 0.120 * growth
		forearm *= 1.0 + 0.090 * growth
		thigh *= 1.0 + 0.080 * growth
		calf *= 1.0 + 0.070 * growth
	else:
		shoulder *= 1.0 + 0.030 * growth
		chest *= 1.0 + 0.035 * growth
		upper_arm *= 1.0 + 0.060 * growth
		forearm *= 1.0 + 0.045 * growth
		thigh *= 1.0 + 0.040 * growth
		calf *= 1.0 + 0.035 * growth

	# Natural human limits. These keep every option and every growth step sane.
	height = clampf(height, 1.50 if not is_male else 1.64, 1.78 if not is_male else 1.88)
	head_width = clampf(head_width, 0.132, 0.178)
	head_height = clampf(head_height, 0.208, 0.268)
	shoulder = clampf(shoulder, 0.30, 0.54 if is_male else 0.43)
	chest = clampf(chest, 0.24, 0.40 if is_male else 0.34)
	waist = clampf(waist, 0.20, 0.36 if is_male else 0.30)
	hip = clampf(hip, 0.26, 0.37 if is_male else 0.39)
	chest_depth = clampf(chest_depth, 0.16, 0.25)
	waist_depth = clampf(waist_depth, 0.13, 0.23)
	hip_depth = clampf(hip_depth, 0.17, 0.25)
	neck_radius = clampf(neck_radius, 0.040, 0.066)
	upper_arm = clampf(upper_arm, 0.032, 0.080 if is_male else 0.064)
	forearm = clampf(forearm, 0.027, 0.062 if is_male else 0.052)
	thigh = clampf(thigh, 0.055, 0.122 if is_male else 0.118)
	calf = clampf(calf, 0.038, 0.078 if is_male else 0.070)

	return {
		"sex": sex,
		"height": height,
		"head_height": head_height,
		"head_width": head_width,
		"neck_height": neck_height,
		"neck_radius": neck_radius,
		"torso_length": torso_length,
		"leg_length": leg_length,
		"arm_length": arm_length,
		"shoulder_width": shoulder,
		"chest_width": chest,
		"chest_depth": chest_depth,
		"waist_width": waist,
		"waist_depth": waist_depth,
		"hip_width": hip,
		"hip_depth": hip_depth,
		"upper_arm_radius": upper_arm,
		"forearm_radius": forearm,
		"thigh_radius": thigh,
		"calf_radius": calf,
		"combat_progress": progress,
		"growth": growth,
		"eyes": str(clean["eyes"]),
		"eye_color": str(clean["eye_color"]),
		"brows": str(clean["brows"]),
		"mouth": str(clean["mouth"]),
		"cheeks": str(clean["cheeks"]),
		"jaw": str(clean["jaw"]),
		"hair": str(clean["hair"]),
		"skin": str(clean["skin"]),
		"hair_color": str(clean["hair_color"]),
		"leg_shape": leg_shape,
	}


static func avatar_signature(profile, combat_seconds: float = 0.0) -> String:
	var clean := sanitize(profile)
	return JSON.stringify({"profile": clean, "resolved": resolve(clean, combat_seconds)})


static func summary(profile, combat_seconds: float = 0.0) -> String:
	var clean := sanitize(profile)
	var res := resolve(clean, combat_seconds)
	return "%s, %s build, %.2f m" % [
		str(OPTIONS["sex"][clean["sex"]]),
		str(OPTIONS["build"][clean["build"]]),
		float(res["height"]),
	]


static func growth_summary(profile, combat_seconds: float = 0.0) -> String:
	var clean := sanitize(profile)
	var res := resolve(clean, combat_seconds)
	var hours := clampf(combat_seconds, 0.0, COMBAT_HOURS_CAP * 3600.0) / 3600.0
	return "Combat growth: %.1f / %d hours (%d%% of cap)" % [
		hours,
		int(COMBAT_HOURS_CAP),
		roundi(float(res["growth"]) * 100.0),
	]


static func skin_color(skin_id: String) -> Color:
	match skin_id:
		"porcelain":
			return Color(0.93, 0.80, 0.72)
		"light":
			return Color(0.84, 0.68, 0.57)
		"warm":
			return Color(0.74, 0.56, 0.44)
		"tan":
			return Color(0.62, 0.45, 0.34)
		"brown":
			return Color(0.46, 0.32, 0.24)
		"deep":
			return Color(0.30, 0.20, 0.15)
	return Color(0.74, 0.56, 0.44)


static func hair_color(hair_color_id: String) -> Color:
	match hair_color_id:
		"black":
			return Color(0.06, 0.055, 0.06)
		"brown":
			return Color(0.24, 0.15, 0.10)
		"auburn":
			return Color(0.42, 0.18, 0.10)
		"sand":
			return Color(0.66, 0.53, 0.34)
		"silver":
			return Color(0.68, 0.69, 0.72)
	return Color(0.24, 0.15, 0.10)


static func eye_color(eye_color_id: String) -> Color:
	match eye_color_id:
		"dark":
			return Color(0.10, 0.075, 0.06)
		"brown":
			return Color(0.33, 0.20, 0.10)
		"green":
			return Color(0.20, 0.38, 0.24)
		"blue":
			return Color(0.20, 0.36, 0.58)
		"grey":
			return Color(0.42, 0.48, 0.52)
	return Color(0.10, 0.075, 0.06)
