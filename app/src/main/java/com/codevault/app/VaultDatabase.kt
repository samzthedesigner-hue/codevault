package com.codevault.app

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import org.json.JSONArray
import org.json.JSONObject

class VaultDatabase(context: Context) : SQLiteOpenHelper(context, "codevault_local.db", null, 2) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE snippets(id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,language TEXT NOT NULL,tags TEXT NOT NULL,code TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL,server_id TEXT)""")
        db.execSQL("""CREATE TABLE mirror_items(id TEXT PRIMARY KEY,source_db TEXT NOT NULL,kind TEXT NOT NULL,title TEXT NOT NULL,subtitle TEXT NOT NULL,content TEXT NOT NULL,payload TEXT NOT NULL,synced_at INTEGER NOT NULL)""")
        db.execSQL("CREATE INDEX idx_snippets_updated ON snippets(updated_at DESC)")
        db.execSQL("CREATE INDEX idx_mirror_title ON mirror_items(title)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        if (oldVersion < 2) db.execSQL("ALTER TABLE snippets ADD COLUMN server_id TEXT")
    }
    fun serverId(localId: Long): String? {
        val c=readableDatabase.rawQuery("SELECT server_id FROM snippets WHERE id=?", arrayOf(localId.toString()))
        c.use { return if(it.moveToFirst()) it.getString(0) else null }
    }
    fun setServerId(localId: Long, serverId: String) {
        val values=ContentValues().apply { put("server_id",serverId) }
        writableDatabase.update("snippets",values,"id=?",arrayOf(localId.toString()))
    }

    fun saveSnippet(id: Long?, title: String, language: String, tags: JSONArray, code: String): Long {
        val now=System.currentTimeMillis()
        val values=ContentValues().apply {
            put("title",title); put("language",language); put("tags",tags.toString()); put("code",code); put("updated_at",now)
            if(id==null) put("created_at",now)
        }
        return if(id==null) writableDatabase.insert("snippets",null,values) else {
            writableDatabase.update("snippets",values,"id=?", arrayOf(id.toString())); id
        }
    }
    fun snippets(query:String=""): List<JSONObject> {
        val rows=readableDatabase.rawQuery("SELECT * FROM snippets WHERE title LIKE ? OR language LIKE ? OR tags LIKE ? OR code LIKE ? ORDER BY updated_at DESC",
            arrayOf("%$query%","%$query%","%$query%","%$query%"))
        val out=mutableListOf<JSONObject>()
        rows.use { while(it.moveToNext()) out.add(JSONObject().put("id",it.getLong(0).toString()).put("title",it.getString(1)).put("language",it.getString(2)).put("tags",JSONArray(it.getString(3))).put("code",it.getString(4))) }
        return out
    }
    fun deleteSnippet(id:String) { writableDatabase.delete("snippets","id=?",arrayOf(id)) }
    fun clearSnippets() { writableDatabase.delete("snippets",null,null) }

    fun upsertMirror(id:String,sourceDb:String,kind:String,title:String,subtitle:String,content:String,payload:JSONObject) {
        val v=ContentValues().apply { put("id",id);put("source_db",sourceDb);put("kind",kind);put("title",title);put("subtitle",subtitle);put("content",content);put("payload",payload.toString());put("synced_at",System.currentTimeMillis()) }
        writableDatabase.insertWithOnConflict("mirror_items",null,v,SQLiteDatabase.CONFLICT_REPLACE)
    }
    fun mirrorItems(query:String=""): List<JSONObject> {
        val c=readableDatabase.rawQuery("SELECT id,source_db,kind,title,subtitle,content,payload FROM mirror_items WHERE kind IN ('source_file','code_snippet') AND content IS NOT NULL AND TRIM(content)<>'' AND title NOT LIKE 'Hugging Face dataset%' AND subtitle NOT LIKE '%Dataset%' AND payload NOT LIKE '%\"record_kind\":\"dataset_sample"%' AND (title LIKE ? OR subtitle LIKE ? OR content LIKE ? OR payload LIKE ?) ORDER BY synced_at DESC",
            arrayOf("%$query%","%$query%","%$query%","%$query%"))
        val out=mutableListOf<JSONObject>()
        c.use { while(it.moveToNext()) out.add(JSONObject().put("id",it.getString(0)).put("source_db",it.getString(1)).put("kind",it.getString(2)).put("title",it.getString(3)).put("subtitle",it.getString(4)).put("content",it.getString(5)).put("payload",JSONObject(it.getString(6)))) }
        return out
    }
    fun purgeDiagnosticMirrorItems() {
        // The mirror is a code-content view, not a cache of repository metadata,
        // dataset listings, sync events, or export bookkeeping.
        writableDatabase.delete(
            "mirror_items",
            "kind NOT IN ('source_file','code_snippet') OR content IS NULL OR TRIM(content)='' OR title LIKE '[CodeVault Sync Probe]%' OR title LIKE 'Hugging Face dataset%' OR subtitle LIKE '%Dataset%' OR content LIKE 'Three-database read/write probe:%' OR payload LIKE '%system-probe%' OR payload LIKE '%\"record_kind\":\"dataset_sample\"%'",
            null
        )
    }
    fun mirrorCount():Int { val c=readableDatabase.rawQuery("SELECT COUNT(*) FROM mirror_items",null);c.use{it.moveToFirst();return it.getInt(0)} }
}