@tool
extends VBoxContainer

const DEFAULT_STUDIO_URL := "http://127.0.0.1:8190"
const POLL_INTERVAL_SEC := 5.0

var _editor_interface: EditorInterface = null
var _url_edit: LineEdit = null
var _mode_opt: OptionButton = null
var _target_opt: OptionButton = null
var _root_override_edit: LineEdit = null
var _preserve_uid_chk: CheckBox = null
var _auto_poll_chk: CheckBox = null
var _sync_btn: Button = null
var _refresh_btn: Button = null
var _status_lbl: Label = null
var _log_box: RichTextLabel = null
var _poll_timer: Timer = null

var _busy: bool = false
var _items: Array[Dictionary] = []


func setup(editor_interface: EditorInterface) -> void:
	_editor_interface = editor_interface


func _ready() -> void:
	size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_theme_constant_override("separation", 6)

	var header := Label.new()
	header.text = "Spiffy Asset Studio Live Sync"
	header.add_theme_font_size_override("font_size", 14)
	add_child(header)

	var url_row := HBoxContainer.new()
	var url_lbl := Label.new()
	url_lbl.text = "URL"
	url_row.add_child(url_lbl)
	_url_edit = LineEdit.new()
	_url_edit.text = DEFAULT_STUDIO_URL
	_url_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	url_row.add_child(_url_edit)
	add_child(url_row)

	var mode_row := HBoxContainer.new()
	_mode_opt = OptionButton.new()
	_mode_opt.add_item("Exported Pack", 0)
	_mode_opt.add_item("Project Workspace", 1)
	_mode_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_mode_opt.item_selected.connect(_on_mode_changed)
	mode_row.add_child(_mode_opt)
	_refresh_btn = Button.new()
	_refresh_btn.text = "Refresh"
	_refresh_btn.pressed.connect(_refresh_targets)
	mode_row.add_child(_refresh_btn)
	add_child(mode_row)

	_target_opt = OptionButton.new()
	_target_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	add_child(_target_opt)

	_root_override_edit = LineEdit.new()
	_root_override_edit.placeholder_text = "Optional res:// root override (blank = pack default)"
	_root_override_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	add_child(_root_override_edit)

	_preserve_uid_chk = CheckBox.new()
	_preserve_uid_chk.text = "Preserve existing .import UIDs"
	_preserve_uid_chk.button_pressed = true
	add_child(_preserve_uid_chk)

	_auto_poll_chk = CheckBox.new()
	_auto_poll_chk.text = "Auto-sync every 5s"
	_auto_poll_chk.button_pressed = false
	_auto_poll_chk.toggled.connect(_on_auto_poll_toggled)
	add_child(_auto_poll_chk)

	var btn_row := HBoxContainer.new()
	_sync_btn = Button.new()
	_sync_btn.text = "Sync Changed Assets"
	_sync_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_sync_btn.pressed.connect(_sync_selected)
	btn_row.add_child(_sync_btn)

	var scan_btn := Button.new()
	scan_btn.text = "Rescan"
	scan_btn.pressed.connect(_trigger_rescan)
	btn_row.add_child(scan_btn)
	add_child(btn_row)

	_status_lbl = Label.new()
	_status_lbl.text = "Idle — click Refresh to connect."
	_status_lbl.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	add_child(_status_lbl)

	_log_box = RichTextLabel.new()
	_log_box.scroll_following = true
	_log_box.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_log_box.custom_minimum_size = Vector2(0, 140)
	add_child(_log_box)

	_poll_timer = Timer.new()
	_poll_timer.wait_time = POLL_INTERVAL_SEC
	_poll_timer.one_shot = false
	_poll_timer.timeout.connect(_on_poll_timeout)
	add_child(_poll_timer)

	if Engine.is_editor_hint():
		call_deferred("_refresh_targets")


func _base_url() -> String:
	var raw := _url_edit.text.strip_edges() if _url_edit != null else DEFAULT_STUDIO_URL
	if raw.is_empty():
		raw = DEFAULT_STUDIO_URL
	return raw.trim_suffix("/")


func _log(msg: String) -> void:
	if _log_box != null:
		_log_box.append_text(msg + "\n")
	if _status_lbl != null:
		_status_lbl.text = msg


func _set_busy(flag: bool) -> void:
	_busy = flag
	if _sync_btn != null:
		_sync_btn.disabled = flag
	if _refresh_btn != null:
		_refresh_btn.disabled = flag


func _http_get(url: String) -> Dictionary:
	var req := HTTPRequest.new()
	req.timeout = 20.0
	add_child(req)
	var err := req.request(url)
	if err != OK:
		req.queue_free()
		return {"ok": false, "code": 0, "error": "HTTPRequest start failed (%d)" % err, "body": PackedByteArray()}
	var res: Array = await req.request_completed
	req.queue_free()
	var result_code: int = int(res[0])
	var http_code: int = int(res[1])
	var body: PackedByteArray = res[3]
	if result_code != HTTPRequest.RESULT_SUCCESS or http_code < 200 or http_code >= 300:
		return {
			"ok": false,
			"code": http_code,
			"error": "HTTP %d (result=%d) for %s" % [http_code, result_code, url],
			"body": body,
		}
	return {"ok": true, "code": http_code, "error": "", "body": body}


func _on_mode_changed(_idx: int) -> void:
	_refresh_targets()


func _on_auto_poll_toggled(enabled: bool) -> void:
	if _poll_timer == null:
		return
	if enabled:
		_poll_timer.start()
		_log("Auto-sync enabled (every %.0fs)." % POLL_INTERVAL_SEC)
	else:
		_poll_timer.stop()
		_log("Auto-sync paused.")


func _on_poll_timeout() -> void:
	if not _busy and _target_opt != null and _target_opt.item_count > 0:
		_sync_selected()


func _refresh_targets() -> void:
	if _busy:
		return
	_set_busy(true)
	var is_project := _mode_opt != null and _mode_opt.selected == 1
	var endpoint := "%s/api/projects" % _base_url() if is_project else "%s/api/packs" % _base_url()
	var resp := await _http_get(endpoint)
	_set_busy(false)
	if not resp["ok"]:
		_log("Connect failed: %s" % String(resp["error"]))
		return

	var parsed = JSON.parse_string(resp["body"].get_string_from_utf8())
	if typeof(parsed) != TYPE_DICTIONARY:
		_log("Unexpected JSON response from %s" % endpoint)
		return

	_items.clear()
	_target_opt.clear()
	var raw_list: Array = parsed.get("projects", []) if is_project else parsed.get("packs", [])
	for entry in raw_list:
		if typeof(entry) != TYPE_DICTIONARY:
			continue
		if is_project:
			var pid := String(entry.get("id", ""))
			var pname := String(entry.get("name", pid))
			if not pid.is_empty():
				_items.append({"id": pid, "label": pname})
				_target_opt.add_item("%s (%s)" % [pname, pid])
		else:
			var pack_id := String(entry.get("pack_id", ""))
			if not pack_id.is_empty():
				_items.append({"id": pack_id, "label": pack_id})
				_target_opt.add_item(pack_id)

	if _items.is_empty():
		_log("Connected, but no %s found yet." % ("projects" if is_project else "exported packs"))
	else:
		_log("Loaded %d %s from Studio." % [_items.size(), "projects" if is_project else "packs"])


func _normalize_target_res_path(entry: Dictionary) -> String:
	var override_root := _root_override_edit.text.strip_edges() if _root_override_edit != null else ""
	var rel_path := String(entry.get("rel_path", "")).strip_edges().replace("\\", "/").trim_prefix("/")
	var res_path := ""
	if not override_root.is_empty():
		if not override_root.begins_with("res://"):
			override_root = "res://" + override_root.trim_prefix("/")
		res_path = override_root.trim_suffix("/") + "/" + rel_path
	else:
		res_path = String(entry.get("res_path", "")).strip_edges()
	if not res_path.begins_with("res://") or res_path.contains(".."):
		return ""
	return res_path


static func _merge_import_preserving_uid(existing_text: String, incoming_text: String, target_source_res: String = "") -> String:
	var result := incoming_text
	if not target_source_res.is_empty():
		var rewritten := PackedStringArray()
		for line in result.split("\n"):
			if line.strip_edges().begins_with('source_file="'):
				rewritten.append('source_file="%s"' % target_source_res)
			else:
				rewritten.append(line)
		result = "\n".join(rewritten)

	var uid_line := ""
	for line in existing_text.split("\n"):
		var trimmed := line.strip_edges()
		if trimmed.begins_with('uid="uid://'):
			uid_line = trimmed
			break
	if uid_line.is_empty() or result.contains('uid="uid://'):
		return result
	var out_lines := PackedStringArray()
	var injected := false
	for line in result.split("\n"):
		out_lines.append(line)
		if not injected and line.strip_edges().begins_with('type="'):
			out_lines.append(uid_line)
			injected = true
	return "\n".join(out_lines)


func _sync_selected() -> void:
	if _busy:
		return
	if _target_opt == null or _target_opt.selected < 0 or _target_opt.selected >= _items.size():
		_log("Select a pack or project first.")
		return

	_set_busy(true)
	var is_project := _mode_opt != null and _mode_opt.selected == 1
	var item: Dictionary = _items[_target_opt.selected]
	var target_id := String(item["id"])
	var manifest_url := (
		"%s/api/projects/%s/godot_sync_manifest" % [_base_url(), target_id.uri_encode()]
		if is_project
		else "%s/api/packs/%s/godot_sync_manifest" % [_base_url(), target_id.uri_encode()]
	)
	var mresp := await _http_get(manifest_url)
	if not mresp["ok"]:
		_set_busy(false)
		_log("Manifest fetch failed: %s" % String(mresp["error"]))
		return

	var manifest = JSON.parse_string(mresp["body"].get_string_from_utf8())
	if typeof(manifest) != TYPE_DICTIONARY or not manifest.has("files"):
		_set_busy(false)
		_log("Invalid sync manifest payload.")
		return

	var files: Array = manifest.get("files", [])
	var downloaded := 0
	var skipped := 0
	var failed := 0
	var reimport_textures: Array[String] = []
	var preserve_uid := _preserve_uid_chk != null and _preserve_uid_chk.button_pressed

	for raw_entry in files:
		if typeof(raw_entry) != TYPE_DICTIONARY:
			continue
		var entry: Dictionary = raw_entry
		var res_path := _normalize_target_res_path(entry)
		if res_path.is_empty():
			failed += 1
			continue
		var abs_path := ProjectSettings.globalize_path(res_path)
		var expected_sha := String(entry.get("sha256", "")).to_lower()
		var is_import := bool(entry.get("is_import_sidecar", false)) or res_path.ends_with(".import")

		# Skip unchanged non-import files using SHA-256 comparison
		if not is_import and FileAccess.file_exists(res_path) and not expected_sha.is_empty():
			var local_sha := FileAccess.get_sha256(res_path).to_lower()
			if local_sha == expected_sha:
				if res_path.ends_with(".png") and not _valid_import(res_path):
					reimport_textures.append(res_path)
				skipped += 1
				continue

		var file_url := _base_url() + String(entry.get("url", ""))
		var fresp := await _http_get(file_url)
		if not fresp["ok"]:
			failed += 1
			_log("Download error: %s" % String(fresp["error"]))
			continue

		var payload: PackedByteArray = fresp["body"]
		if is_import:
			var target_src := res_path.trim_suffix(".import")
			var existing_txt := FileAccess.get_file_as_string(res_path) if FileAccess.file_exists(res_path) else ""
			var merged_txt := _merge_import_preserving_uid(
				existing_txt if preserve_uid else "",
				payload.get_string_from_utf8(),
				target_src,
			)
			if not existing_txt.is_empty() and merged_txt == existing_txt:
				skipped += 1
				continue
			payload = merged_txt.to_utf8_buffer()

		var parent_dir := abs_path.get_base_dir()
		DirAccess.make_dir_recursive_absolute(parent_dir)

		var fh := FileAccess.open(res_path, FileAccess.WRITE)
		if fh == null:
			failed += 1
			_log("Write failed: %s" % res_path)
			continue
		fh.store_buffer(payload)
		fh.flush()
		var write_error := fh.get_error()
		fh.close()
		if write_error != OK:
			failed += 1
			_log("Write error %s on %s" % [error_string(write_error), res_path])
			continue
		downloaded += 1

		var source := res_path.trim_suffix(".import")
		if source.ends_with(".png") and source not in reimport_textures:
			reimport_textures.append(source)

	if downloaded > 0 or not reimport_textures.is_empty():
		failed += await _trigger_rescan(reimport_textures)
	_set_busy(false)
	var outcome := "Sync failed" if failed > 0 else "Sync complete"
	_log("%s (%s): %d updated, %d unchanged, %d errors." % [outcome, target_id, downloaded, skipped, failed])


func _valid_import(path: String) -> bool:
	var config := ConfigFile.new()
	if config.load(path + ".import") != OK or not config.get_value("remap", "valid", true):
		return false
	var artifact := String(config.get_value("remap", "path", ""))
	if artifact.is_empty() and config.has_section("remap"):
		for key in config.get_section_keys("remap"):
			if key.begins_with("path.") and OS.has_feature(key.trim_prefix("path.")):
				artifact = String(config.get_value("remap", key))
				break
	if artifact.is_empty() or not FileAccess.file_exists(artifact):
		return false
	return FileAccess.get_modified_time(artifact) >= FileAccess.get_modified_time(path)


func _trigger_rescan(reimport_paths: Array[String] = []) -> int:
	if _editor_interface == null or _editor_interface.get_resource_filesystem() == null:
		_log("Reimport failed. Editor filesystem is unavailable.")
		return 1
	var fs := _editor_interface.get_resource_filesystem()
	var deadline := Time.get_ticks_msec() + 30000
	for phase in range(2):
		if phase == 1:
			fs.scan()
			await get_tree().process_frame
		while fs.is_scanning():
			if Time.get_ticks_msec() > deadline:
				_log("Reimport failed. Filesystem scan timed out.")
				return 1
			await get_tree().process_frame
	if reimport_paths.is_empty():
		return 0
	# is_scanning() can turn false before the editor publishes new entries.
	# Wait for the files themselves before calling reimport_files on a first sync.
	for path in reimport_paths:
		while true:
			var folder := fs.get_filesystem_path(path.get_base_dir())
			if folder != null and folder.find_file_index(path.get_file()) >= 0:
				break
			if Time.get_ticks_msec() > deadline:
				_log("Reimport failed for %s. Editor did not index the file." % path)
				return 1
			await get_tree().process_frame
	# reimport_files returns void. Check the result on disk and bypass the resource cache.
	fs.reimport_files(PackedStringArray(reimport_paths))
	var errors := 0
	for path in reimport_paths:
		if not _valid_import(path) or ResourceLoader.load(path, "Texture2D", ResourceLoader.CACHE_MODE_IGNORE) == null:
			errors += 1
			_log("Reimport failed for %s. Check its import settings and the editor Output panel." % path)
	return errors
