import { useState } from "react";
import UploadForm from "./UploadForm.jsx";
import TagFilter from "./TagFilter.jsx";

const UNFILED = "__unfiled__"; // what the API calls "no collection"

function collectionItems({ collections, unfiled, total }, active) {
  const items = [
    { value: null, name: "All", count: total },
    { value: UNFILED, name: "Unfiled", count: unfiled },
    ...collections.map((c) => ({
      value: c.collection,
      name: c.collection,
      count: c.count,
    })),
  ];
  // Keep the selected collection visible after its last note leaves it.
  if (!items.some((item) => item.value === active)) {
    items.push({ value: active, name: active, count: 0 });
  }
  return items;
}

export default function Sidebar({
  filters,
  tags,
  collections,
  onFilter,
  onNew,
  onUploaded,
  onLocked,
}) {
  // Only matters on narrow screens; wider ones always show the panel.
  const [open, setOpen] = useState(false);
  const filtering =
    filters.tag !== null || filters.collection !== null || filters.archived;

  return (
    <aside className="sidebar">
      <div className="sidebar-top">
        <input
          type="search"
          className="search-input"
          placeholder="Search…"
          aria-label="Search notes"
          value={filters.q}
          onChange={(e) => onFilter({ q: e.target.value })}
        />
        <button className="primary-button new-button" onClick={onNew}>
          + New<span className="new-button-extra"> note</span>
        </button>
      </div>

      <button
        className="filters-toggle"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        Filters{filtering ? " (on)" : ""} {open ? "▴" : "▾"}
      </button>

      <div className={`sidebar-panel ${open ? "open" : ""}`}>
        <UploadForm onUploaded={onUploaded} onLocked={onLocked} />

        <h2 className="sidebar-heading">Collections</h2>
        <ul className="collection-list">
          {collectionItems(collections, filters.collection).map((item) => {
            const active = filters.collection === item.value;
            return (
              <li key={item.value ?? ""}>
                <button
                  className={`collection-item ${active ? "active" : ""}`}
                  aria-pressed={active}
                  onClick={() =>
                    onFilter({ collection: active ? null : item.value })
                  }
                >
                  <span className="collection-name">{item.name}</span>
                  <span className="collection-count">{item.count}</span>
                </button>
              </li>
            );
          })}
        </ul>
        <div className="archived-entry">
          <button
            className={`collection-item ${filters.archived ? "active" : ""}`}
            aria-pressed={filters.archived}
            // The other view may not have this tag or collection.
            onClick={() =>
              onFilter({
                archived: !filters.archived,
                tag: null,
                collection: null,
              })
            }
          >
            <span className="collection-name">Archived</span>
            <span className="collection-count">{collections.archived}</span>
          </button>
        </div>

        {(tags.length > 0 || filters.tag !== null) && (
          <h2 className="sidebar-heading">Tags</h2>
        )}
        <TagFilter
          tags={tags}
          active={filters.tag}
          onChange={(tag) => onFilter({ tag })}
        />
      </div>
    </aside>
  );
}
