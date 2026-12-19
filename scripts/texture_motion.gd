extends SceneTree
# Movie Maker proof scene. The Python launcher supplies a private model folder.
var character: Node3D
var player: AnimationPlayer
var caption: Label
var clip_index := -1
var elapsed := 0.0
const CLIPS = ["Idle", "Walk", "Run"]


func _initialize() -> void:
    call_deferred("_setup")


func _setup() -> void:
    var scene := load("res://character.glb") as PackedScene
    if not scene:
        quit(1)
        return
    character = scene.instantiate() as Node3D
    root.add_child(character)
    var players := character.find_children("*", "AnimationPlayer", true, false)
    if players.size() != 1:
        quit(2)
        return
    player = players[0] as AnimationPlayer
    for clip in CLIPS:
        if not player.has_animation(clip):
            push_error("Missing animation " + clip)
            quit(2)
            return
    var bounds := AABB()
    var found := false
    for node in character.find_children("*", "MeshInstance3D", true, false):
        var mesh := node as MeshInstance3D
        var world_box: AABB = mesh.global_transform * mesh.get_aabb()
        bounds = bounds.merge(world_box) if found else world_box
        found = true
    if not found or bounds.size.y <= 0.0:
        quit(2)
        return
    var center := bounds.get_center()
    var height := bounds.size.y
    var camera := Camera3D.new()
    camera.projection = Camera3D.PROJECTION_ORTHOGONAL
    camera.size = height * 1.27
    camera.near = height * 0.02
    camera.far = height * 10
    root.add_child(camera)
    camera.position = center + Vector3(0.35, 0.08, 1.0).normalized() * height * 4
    camera.look_at(center)
    camera.current = true
    var environment_node := WorldEnvironment.new()
    var environment := Environment.new()
    environment.background_mode = Environment.BG_COLOR
    environment.background_color = Color("#26303c")
    environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    environment.ambient_light_color = Color(0.8, 0.83, 0.93)
    environment.ambient_light_energy = 0.65
    environment_node.environment = environment
    root.add_child(environment_node)
    for settings in [[Vector3(-0.45, -0.5, 0.0), 1.1], [Vector3(-0.22, 2.48, 0.0), 0.35]]:
        var light := DirectionalLight3D.new()
        light.rotation = settings[0]
        light.light_energy = settings[1]
        root.add_child(light)
    var canvas := CanvasLayer.new()
    root.add_child(canvas)
    caption = Label.new()
    caption.position = Vector2(26, 18)
    caption.add_theme_font_size_override("font_size", 25)
    canvas.add_child(caption)
    player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
    process_frame.connect(_tick)


func _tick() -> void:
    var new_index := int(elapsed / 2.0)
    if new_index >= CLIPS.size():
        quit()
        return
    if new_index != clip_index:
        clip_index = new_index
        var clip: String = CLIPS[clip_index]
        player.play(clip)
        player.advance(0.0)
        caption.text = "Godot  |  " + clip
        print("PLAYING ", clip)
    player.advance(1.0 / 24.0)
    elapsed += 1.0 / 24.0
