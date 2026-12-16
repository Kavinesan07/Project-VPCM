import React, { useEffect, useState } from "react";
import { ApiError, apiRequest } from "../api";
import Sidebar from "../components/Sidebar";

export default function PurchaseOrders() {
  const [orders, setOrders] = useState([]);
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    apiRequest("/purchase-orders?page=1&page_size=50")
      .then((res) => {
        if (!active) return;
        const list = res.items || [];
        setOrders(list);
        setSelected(list[0] || null);
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Failed to load purchase orders.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const openDetail = async (poId) => {
    setError("");
    try {
      const detail = await apiRequest(`/purchase-orders/${poId}`);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load purchase order.");
    }
  };

  return (
    <Sidebar>
      <div className="container-fluid px-0">
        <div className="surface-card rounded-4 p-4 mb-4">
          <h3 className="fw-bold mb-1">Purchase Orders</h3>
          <p className="text-secondary small mb-0">
            Immutable purchase orders issued with database sequence numbers (`PO-YYYY-NNNNNN`).
          </p>
        </div>

        {error && <div className="alert alert-danger mb-3">{error}</div>}

        <div className="row g-4">
          <div className="col-lg-6">
            <div className="surface-card rounded-4 p-3">
              {loading ? (
                <div className="text-center py-4">
                  <div className="spinner-border text-accent" />
                </div>
              ) : orders.length === 0 ? (
                <p className="text-secondary text-center py-4 mb-0">
                  No purchase orders issued yet.
                </p>
              ) : (
                <div className="table-responsive">
                  <table className="table table-dark table-hover align-middle mb-0">
                    <thead>
                      <tr className="text-secondary small">
                        <th>PO Number</th>
                        <th>Requirement</th>
                        <th>Vendor</th>
                        <th>Total</th>
                      </tr>
                    </thead>
                    <tbody>
                      {orders.map((po) => (
                        <tr
                          key={po.id}
                          onClick={() => openDetail(po.id)}
                          style={{ cursor: "pointer" }}
                          className={selected?.id === po.id ? "table-active" : ""}
                        >
                          <td className="fw-bold text-accent">{po.po_number}</td>
                          <td>{po.requirement_title || `#${po.requirement_id}`}</td>
                          <td className="small text-secondary">
                            {po.vendor_name || `Vendor #${po.vendor_id}`}
                          </td>
                          <td className="fw-semibold">
                            {po.currency}{" "}
                            {Number(po.total_amount).toLocaleString(undefined, {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          <div className="col-lg-6">
            {!selected ? (
              <div className="surface-card rounded-4 p-5 text-center text-secondary">
                Select a Purchase Order to view details.
              </div>
            ) : (
              <div className="surface-card rounded-4 p-4">
                <div className="d-flex justify-content-between align-items-start mb-3">
                  <div>
                    <span className="badge bg-success rounded-pill px-3 py-1 mb-2">
                      ISSUED PO
                    </span>
                    <h4 className="fw-bold text-accent mb-0">{selected.po_number}</h4>
                  </div>
                  <div className="small text-secondary text-end">
                    Issued: {new Date(selected.issued_at).toLocaleString()}
                  </div>
                </div>

                <div className="row g-2 small p-3 rounded-3 bg-app border border-secondary-subtle mb-3">
                  <div className="col-sm-6">
                    <span className="text-secondary">Requirement:</span>{" "}
                    <strong>{selected.requirement_title || `#${selected.requirement_id}`}</strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Vendor:</span>{" "}
                    <strong>{selected.vendor_name || `#${selected.vendor_id}`}</strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Unit Price:</span>{" "}
                    {selected.currency}{" "}
                    {Number(selected.unit_price).toLocaleString(undefined, {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 2,
                    })}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Quantity:</span> {selected.quantity}
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Total Amount:</span>{" "}
                    <strong className="text-accent">
                      {selected.currency}{" "}
                      {Number(selected.total_amount).toLocaleString(undefined, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </strong>
                  </div>
                  <div className="col-sm-6">
                    <span className="text-secondary">Delivery Target:</span>{" "}
                    {selected.delivery_target}
                  </div>
                  <div className="col-12">
                    <span className="text-secondary">Delivery Location:</span>{" "}
                    {selected.delivery_location}
                  </div>
                </div>

                <div>
                  <div className="small text-secondary fw-semibold mb-1">PO Notes</div>
                  <p className="small mb-0 text-light">
                    {selected.notes || "No additional notes."}
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </Sidebar>
  );
}
