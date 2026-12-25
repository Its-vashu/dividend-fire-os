import 'dart:convert';
import 'dart:io';

import 'package:path_provider/path_provider.dart';

import '../models/edit_queue.dart';

const kQueueFileName = 'wealth_os_edit_queue.json';

/// Reads/writes a string at `path`. Production uses real files; tests inject an in-memory
/// fake so they never touch actual device storage (there usually isn't any in a test run).
typedef FileReader = Future<String?> Function(String path);
typedef FileWriter = Future<void> Function(String path, String contents);

/// The on-device queue file, kept as ONE continuously-synced file rather than a separate
/// "draft" + "export" pair — every add/edit/delete writes straight through, so "export"
/// just means showing where that same file already is, never a second, possibly-stale
/// copy of the queue.
class EditQueueStore {
  final FileReader _read;
  final FileWriter _write;
  final Future<String> Function() _resolveDir;

  EditQueueStore({
    FileReader? read,
    FileWriter? write,
    Future<String> Function()? resolveDir,
  })  : _read = read ?? _defaultRead,
        _write = write ?? _defaultWrite,
        _resolveDir = resolveDir ?? _defaultResolveDir;

  static Future<String> _defaultResolveDir() async {
    // getExternalStorageDirectory() -> the app's OWN sandboxed folder under
    // /storage/emulated/0/Android/data/<applicationId>/files — readable by
    // `adb exec-out cat` with no `run-as` and no storage permission, because it is the
    // app's external (not internal) storage. This is deliberately NOT shared/public
    // storage — nothing here is meant to be visible to other apps, only to adb.
    final dir = await getExternalStorageDirectory();
    if (dir == null) {
      throw StateError('External storage not available on this device.');
    }
    return dir.path;
  }

  static Future<String?> _defaultRead(String path) async {
    final f = File(path);
    if (!await f.exists()) return null;
    return f.readAsString();
  }

  static Future<void> _defaultWrite(String path, String contents) async {
    final f = File(path);
    await f.parent.create(recursive: true);
    await f.writeAsString(contents);
  }

  Future<String> filePath() async => '${await _resolveDir()}/$kQueueFileName';

  /// Never throws. `path_provider`'s external-storage lookup is Android-only — it
  /// throws `UnsupportedError` on any other platform (including a plain `flutter test`
  /// host, which is not a real Android runtime). A screen that can't resolve the queue
  /// path yet must still open with an honest "no pending edits" rather than crash the
  /// whole tab — the same "degrade, never fabricate, never crash" rule the rest of this
  /// app already follows for a corrupt or missing bundle file.
  Future<EditQueue> load() async {
    String path;
    try {
      path = await filePath();
    } catch (_) {
      return EditQueue.empty;
    }
    final raw = await _read(path);
    if (raw == null || raw.trim().isEmpty) return EditQueue.empty;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic>) return EditQueue.fromJson(decoded);
      return EditQueue.empty;
    } on FormatException {
      return EditQueue.empty; // a corrupt file reads as empty; it is never guessed at
    }
  }

  Future<void> _persist(EditQueue q) async {
    final path = await filePath();
    await _write(path, const JsonEncoder.withIndent('  ').convert(q.toJson()));
  }

  Future<EditQueue> add(EditEntry entry) async {
    final next = (await load()).withAdded(entry);
    await _persist(next);
    return next;
  }

  Future<EditQueue> remove(String localId) async {
    final next = (await load()).withRemoved(localId);
    await _persist(next);
    return next;
  }

  /// Called only after the owner confirms, on the laptop, that
  /// `mobile/tool/apply_edit_queue.py` actually ran against this exact file. The phone has
  /// no way to know that on its own — it never auto-clears.
  Future<void> clear() async => _persist(EditQueue.empty);
}
