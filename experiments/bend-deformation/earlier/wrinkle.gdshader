shader_type spatial;
uniform sampler2D wrinkle_normal : hint_normal, filter_linear_mipmap;
uniform float wrinkle_strength : hint_range(0.0,1.0) = 0.0;
void fragment() {
    vec3 n = texture(wrinkle_normal, UV).xyz * 2.0 - 1.0;
    vec3 mixed_normal = normalize(mix(vec3(0.0,0.0,1.0),n,wrinkle_strength));
    NORMAL_MAP = mixed_normal * 0.5 + 0.5;
    ALBEDO = vec3(0.066,0.148,0.202);
    ROUGHNESS = 0.62;
}
