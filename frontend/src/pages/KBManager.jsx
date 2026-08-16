import { useEffect, useState, useRef } from "react";
import { fetchJSON, operatorAuthHeaders } from "../api/client";
import "../styles/kb.css";

export default function KBManager() {
  const [docs, setDocs] = useState([]);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef(null);

  const load = () => {
    fetchJSON("/api/kb/documents").then(setDocs).catch(console.error);
  };

  useEffect(() => { load(); }, []);

  const handleUpload = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("http://localhost:8000/api/kb/documents", {
        method: "POST",
        headers: operatorAuthHeaders(),
        body: formData,
      });
      if (!res.ok) {
        const err = await res.json();
        alert("Error: " + (err.detail || res.statusText));
      } else {
        fileRef.current.value = "";
        load();
      }
    } catch (e) {
      alert("Upload failed: " + e.message);
    }
    setUploading(false);
  };

  const handleDelete = async (id, source) => {
    if (!confirm(`Delete "${source}"? This removes all chunks from the KB.`)) return;
    try {
      await fetch(`http://localhost:8000/api/kb/documents/${id}`, {
        method: "DELETE",
        headers: operatorAuthHeaders(),
      });
      load();
    } catch (e) {
      alert("Delete failed: " + e.message);
    }
  };

  return (
    <div className="kb-page">
      <h2>Knowledge Base</h2>

      <div className="kb-upload card">
        <label>Upload a document (.md or .txt)</label>
        <div className="kb-upload-row">
          <input type="file" ref={fileRef} accept=".md,.txt" />
          <button
            className="btn btn-primary"
            onClick={handleUpload}
            disabled={uploading}
          >
            {uploading ? "Uploading…" : "Upload"}
          </button>
        </div>
      </div>

      <div className="kb-docs card">
        <table>
          <thead>
            <tr>
              <th>Source</th>
              <th>Chunks</th>
              <th>Hash</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {docs.map((doc) => (
              <tr key={doc.id}>
                <td className="kb-source">{doc.source}</td>
                <td>{doc.chunk_count}</td>
                <td className="kb-hash">{doc.content_hash.slice(0, 12)}…</td>
                <td>
                  <button
                    className="btn btn-danger btn-sm"
                    onClick={() => handleDelete(doc.id, doc.source)}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {docs.length === 0 && <p className="muted">No documents in the KB.</p>}
      </div>
    </div>
  );
}
