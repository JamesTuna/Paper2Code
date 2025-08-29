import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { useDropzone } from 'react-dropzone';
import ReactMarkdown from 'react-markdown';
import { Document, Page, pdfjs } from 'react-pdf';
import Prism from 'prismjs';
import 'prismjs/themes/prism-tomorrow.css';
import 'prismjs/components/prism-python';
import 'prismjs/components/prism-json';
import 'prismjs/components/prism-yaml';
import 'prismjs/components/prism-bash';
import 'prismjs/components/prism-javascript';
import 'prismjs/components/prism-typescript';
import 'prismjs/components/prism-jsx';
import 'prismjs/components/prism-tsx';
import './App.css';

// Configure PDF.js worker - use local file to avoid CORS issues
pdfjs.GlobalWorkerOptions.workerSrc = '/pdf.worker.min.js';

// Debug worker configuration
console.log('🔧 PDF.js Configuration:', {
  apiVersion: pdfjs.version,
  workerSrc: pdfjs.GlobalWorkerOptions.workerSrc
});

// Dynamic API base URL - uses the same host as the frontend
// Fallback to port 8000 if REACT_APP_BACKEND_PORT is not set
const BACKEND_PORT = process.env.REACT_APP_BACKEND_PORT || '8000';
const API_BASE = `${window.location.protocol}//${window.location.hostname}:${BACKEND_PORT}/api`;

function App() {
  const [papers, setPapers] = useState([]);
  const [selectedPaper, setSelectedPaper] = useState(null);
  const [codeContent, setCodeContent] = useState('');
  const [selectedFile, setSelectedFile] = useState('');
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [stats, setStats] = useState({});
  const [uploading, setUploading] = useState(false);
  const [showPdfPreview, setShowPdfPreview] = useState(false);
  const [showErrorDetails, setShowErrorDetails] = useState(false);
  const [logFiles, setLogFiles] = useState([]);
  const [loadingLogs, setLoadingLogs] = useState(false);
  const [logContent, setLogContent] = useState(null);
  const [loadingLogContent, setLoadingLogContent] = useState(false);
  const [showFullLog, setShowFullLog] = useState(false);
  
  // PDF state management with forced updates
  const [pdfState, setPdfState] = useState({
    numPages: null,
    pageNumber: 1,
    documentKey: Date.now()
  });

  // Trigger syntax highlighting when code content changes
  useEffect(() => {
    if (codeContent) {
      setTimeout(() => {
        Prism.highlightAll();
      }, 100);
    }
  }, [codeContent, selectedFile]);

  // Debug PDF state changes
  useEffect(() => {
    console.log('🔄 PDF state updated:', pdfState);
  }, [pdfState]);

  const fetchPapers = useCallback(async () => {
    try {
      const params = {};
      if (searchTerm) params.search = searchTerm;
      if (statusFilter) params.status = statusFilter;
      
      const response = await axios.get(`${API_BASE}/papers`, { params });
      setPapers(response.data.papers);
    } catch (error) {
      console.error('Error fetching papers:', error);
    }
  }, [searchTerm, statusFilter]);

  const fetchStats = useCallback(async () => {
    try {
      const response = await axios.get(`${API_BASE}/stats`);
      setStats(response.data);
    } catch (error) {
      console.error('Error fetching stats:', error);
    }
  }, []);

  useEffect(() => {
    fetchPapers();
    fetchStats();
    
    // DISABLE auto-refresh completely for testing
    // const interval = setInterval(() => {
    //   fetchPapers();
    //   fetchStats();
    // }, 5000);
    // return () => clearInterval(interval);
  }, [searchTerm, statusFilter, fetchPapers, fetchStats]);

  const onDrop = useCallback(async (acceptedFiles) => {
    setUploading(true);
    const formData = new FormData();
    acceptedFiles.forEach(file => {
      formData.append('files', file);
    });

    try {
      await axios.post(`${API_BASE}/upload`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' }
      });
      fetchPapers();
      fetchStats();
    } catch (error) {
      console.error('Upload error:', error);
      alert('Upload failed: ' + error.message);
    } finally {
      setUploading(false);
    }
  }, [fetchPapers, fetchStats]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: { 'application/pdf': ['.pdf'] },
    multiple: true
  });

  const viewPaperDetails = async (paperId) => {
    try {
      const response = await axios.get(`${API_BASE}/paper/${paperId}`);
      setSelectedPaper(response.data);
      setCodeContent('');
      setSelectedFile('');
      setShowErrorDetails(false); // Reset error details visibility
      setLogFiles([]); // Reset log files
      setLogContent(null); // Reset log content
      setShowFullLog(false); // Reset full log display
    } catch (error) {
      console.error('Error fetching paper details:', error);
    }
  };

  const fetchLogFiles = async (paperId) => {
    if (loadingLogs) return; // Prevent duplicate requests
    
    setLoadingLogs(true);
    try {
      const response = await axios.get(`${API_BASE}/paper/${paperId}/logs`);
      setLogFiles(response.data.logs || []);
    } catch (error) {
      console.error('Error fetching log files:', error);
      setLogFiles([]);
    } finally {
      setLoadingLogs(false);
    }
  };

  const fetchLogContent = async (paperId, filename = null) => {
    if (loadingLogContent) return; // Prevent duplicate requests
    
    setLoadingLogContent(true);
    try {
      const url = filename 
        ? `${API_BASE}/paper/${paperId}/log-content?filename=${encodeURIComponent(filename)}`
        : `${API_BASE}/paper/${paperId}/log-content`;
      
      const response = await axios.get(url);
      setLogContent(response.data);
    } catch (error) {
      console.error('Error fetching log content:', error);
      setLogContent(null);
    } finally {
      setLoadingLogContent(false);
    }
  };

  const viewCodeFile = async (paperId, filePath) => {
    try {
      // Check if it's an image file
      const extension = filePath.split('.').pop().toLowerCase();
      if (['png', 'jpg', 'jpeg', 'gif', 'svg', 'bmp', 'webp'].includes(extension)) {
        // For images, just set the file path, don't fetch content
        setCodeContent(null);
        setSelectedFile(filePath);
      } else {
        const response = await axios.get(`${API_BASE}/paper/${paperId}/code/${filePath}`);
        setCodeContent(response.data.content);
        setSelectedFile(filePath);
        
        // Trigger syntax highlighting after content is set
        setTimeout(() => {
          Prism.highlightAll();
        }, 100);
      }
    } catch (error) {
      console.error('Error fetching code:', error);
    }
  };

  const deletePaper = async (paperId, paperTitle, event) => {
    event.stopPropagation(); // Prevent triggering paper selection
    
    if (!window.confirm(`Are you sure you want to delete "${paperTitle}" and all its associated files?`)) {
      return;
    }

    try {
      const response = await axios.delete(`${API_BASE}/paper/${paperId}`);
      if (response.status === 200) {
        alert(response.data.message);
        // Refresh the papers list
        fetchPapers();
        // Clear selected paper if it was deleted
        if (selectedPaper?.id === paperId) {
          setSelectedPaper(null);
          setCodeContent('');
          setSelectedFile('');
        }
      }
    } catch (error) {
      console.error('Error deleting paper:', error);
      alert('Failed to delete paper: ' + (error.response?.data?.detail || error.message));
    }
  };

  const getStatusColor = (status) => {
    switch (status) {
      case 'completed': return '#4caf50';
      case 'processing': return '#ff9800';
      case 'failed': return '#f44336';
      default: return '#9e9e9e';
    }
  };

  const onDocumentLoadSuccess = ({ numPages }) => {
    console.log('📄 PDF loaded:', numPages, 'pages');
    setPdfState(prev => ({
      ...prev,
      numPages: numPages
      // Keep existing pageNumber, don't reset to 1
    }));
  };

  const onDocumentLoadError = (error) => {
    console.error('📄 PDF loading error:', error);
    // Try to provide helpful error messages
    if (error.message.includes('version')) {
      console.log('🔧 PDF.js version info:', {
        apiVersion: pdfjs.version,
        workerSrc: pdfjs.GlobalWorkerOptions.workerSrc
      });
    }
    // Only show alert for serious errors, not transport issues
    if (!error.message.includes('Transport destroyed')) {
      alert(`PDF loading failed: ${error.message || 'Unknown error'}. Please try downloading the PDF instead.`);
    }
  };

  const goToPrevPage = () => {
    console.log('⬅️ Previous page clicked. Current:', pdfState.pageNumber);
    if (pdfState.pageNumber > 1) {
      setPdfState(prev => ({
        ...prev,
        pageNumber: prev.pageNumber - 1
      }));
    }
  };

  const goToNextPage = () => {
    console.log('➡️ Next page clicked. Current:', pdfState.pageNumber, 'Total:', pdfState.numPages);
    if (pdfState.numPages && pdfState.pageNumber < pdfState.numPages) {
      setPdfState(prev => ({
        ...prev,
        pageNumber: prev.pageNumber + 1
      }));
    }
  };

  const togglePdfPreview = () => {
    const newShowPdfPreview = !showPdfPreview;
    setShowPdfPreview(newShowPdfPreview);
    
    if (newShowPdfPreview) {
      // Opening PDF - clear code content and reset PDF state
      setCodeContent('');
      setSelectedFile('');
      setPdfState({
        numPages: null,
        pageNumber: 1,
        documentKey: Date.now()
      });
    }
  };

  const getFileExtension = (filename) => {
    return filename.split('.').pop().toLowerCase();
  };

  const renderCodeContent = (content, filename) => {
    const extension = getFileExtension(filename);
    
    // Handle image files - content will be null for images
    if (['png', 'jpg', 'jpeg', 'gif', 'svg', 'bmp', 'webp'].includes(extension)) {
      const imageUrl = `${API_BASE}/paper/${selectedPaper.id}/code/${filename}`;
      return (
        <div className="image-content" style={{ textAlign: 'center', padding: '20px' }}>
          <h4 style={{ marginBottom: '15px', color: '#333' }}>📸 {filename}</h4>
          <img 
            src={imageUrl} 
            alt={filename}
            style={{ 
              maxWidth: '100%', 
              maxHeight: '80vh',
              width: 'auto',
              height: 'auto',
              border: '1px solid #ddd', 
              borderRadius: '8px',
              boxShadow: '0 4px 8px rgba(0,0,0,0.1)',
              backgroundColor: 'white',
              cursor: 'zoom-in'
            }}
            onClick={() => window.open(imageUrl, '_blank')}
            onError={(e) => {
              console.error('Image load error:', e);
              e.target.style.display = 'none';
              if (e.target.nextSibling) {
                e.target.nextSibling.style.display = 'block';
              }
            }}
          />
          <div style={{ display: 'none', color: '#666', fontStyle: 'italic', marginTop: '20px' }}>
            ❌ Failed to load image: {filename}
            <br />
            <a href={imageUrl} target="_blank" rel="noopener noreferrer" style={{ color: '#2196f3' }}>
              Try opening directly
            </a>
          </div>
          <div style={{ marginTop: '15px', fontSize: '14px', color: '#666' }}>
            <button
              onClick={() => window.open(imageUrl, '_blank')}
              style={{ 
                color: '#2196f3', 
                backgroundColor: '#f8f9fa',
                border: '1px solid #2196f3',
                padding: '5px 15px',
                borderRadius: '4px',
                cursor: 'pointer',
                marginRight: '10px'
              }}
            >
              🔍 Open Full Size
            </button>
            <a 
              href={imageUrl} 
              download={filename}
              style={{ 
                color: '#2196f3', 
                textDecoration: 'none',
                padding: '5px 15px',
                border: '1px solid #2196f3',
                borderRadius: '4px',
                backgroundColor: '#f8f9fa',
                display: 'inline-block'
              }}
            >
              📥 Download Image
            </a>
          </div>
        </div>
      );
    }
    
    // Handle markdown files
    if (extension === 'md') {
      return (
        <div className="markdown-content" style={{ padding: '20px', maxWidth: '900px', margin: '0 auto' }}>
          <ReactMarkdown>{content}</ReactMarkdown>
        </div>
      );
    } 
    
    // Handle code files with syntax highlighting
    if (['py', 'js', 'jsx', 'ts', 'tsx', 'json', 'yml', 'yaml', 'sh', 'bash'].includes(extension)) {
      // Map file extensions to Prism language classes
      const languageMap = {
        'py': 'python',
        'js': 'javascript',
        'jsx': 'jsx',
        'ts': 'typescript',
        'tsx': 'tsx',
        'json': 'json',
        'yml': 'yaml',
        'yaml': 'yaml',
        'sh': 'bash',
        'bash': 'bash'
      };
      
      const language = languageMap[extension] || extension;
      
      return (
        <div style={{ position: 'relative' }}>
          <div style={{ 
            position: 'absolute', 
            top: '10px', 
            right: '10px', 
            backgroundColor: 'rgba(0,0,0,0.6)', 
            color: 'white', 
            padding: '5px 10px', 
            borderRadius: '4px',
            fontSize: '12px',
            zIndex: 1
          }}>
            {extension.toUpperCase()}
          </div>
          <pre className={`language-${language}`} style={{ 
            borderRadius: '8px', 
            fontSize: '14px',
            lineHeight: '1.5',
            overflow: 'auto',
            maxHeight: '80vh'
          }}>
            <code className={`language-${language}`}>{content}</code>
          </pre>
        </div>
      );
    } 
    
    // Handle other text files
    return (
      <pre style={{ 
        backgroundColor: '#f5f5f5', 
        padding: '15px', 
        borderRadius: '8px',
        overflow: 'auto',
        maxHeight: '80vh',
        fontSize: '14px',
        lineHeight: '1.5'
      }}>
        <code>{content}</code>
      </pre>
    );
  };

  const renderErrorDetails = (errorMessage) => {
    if (!errorMessage) return null;
    
    // Check if error message contains log file path
    const hasLogPath = errorMessage.includes('Log file:') || errorMessage.includes('.log');
    
    return (
      <div className="error-details">
        <div 
          className="error-collapsible" 
          onClick={() => {
            const newShowDetails = !showErrorDetails;
            setShowErrorDetails(newShowDetails);
            
            // Fetch log content when expanding error details for failed tasks
            if (newShowDetails && selectedPaper && selectedPaper.status === 'failed') {
              fetchLogContent(selectedPaper.id);
              fetchLogFiles(selectedPaper.id);
            }
          }}
        >
          <strong>
            {showErrorDetails ? '▼' : '▶'} Error Details & Logs
            {hasLogPath && ' 📋'}
          </strong>
        </div>
        {showErrorDetails && (
          <div>
            {/* Original Error Message */}
            <div style={{ marginBottom: '15px', padding: '10px', backgroundColor: '#ffebee', borderRadius: '4px' }}>
              <strong style={{ color: '#c62828' }}>Original Error Message:</strong>
              <div style={{ marginTop: '8px', fontFamily: 'monospace', fontSize: '13px' }}>
                {errorMessage}
              </div>
            </div>
            
            {/* Log Content Section */}
            {selectedPaper && selectedPaper.status === 'failed' && (
              <div>
                {loadingLogContent ? (
                  <div style={{ padding: '20px', textAlign: 'center', color: '#666' }}>
                    <div>🔍 Loading detailed error information from logs...</div>
                  </div>
                ) : logContent ? (
                  <div>
                    {/* Error Summary */}
                    {logContent.parsed?.error_summary && (
                      <div style={{ 
                        marginBottom: '15px', 
                        padding: '15px', 
                        backgroundColor: '#fff3e0', 
                        borderRadius: '4px',
                        border: '1px solid #ff9800'
                      }}>
                        <strong style={{ color: '#e65100', display: 'block', marginBottom: '10px' }}>
                          🚨 Detailed Error Analysis:
                        </strong>
                        <pre style={{ 
                          whiteSpace: 'pre-wrap', 
                          margin: 0, 
                          fontFamily: 'monospace', 
                          fontSize: '13px',
                          lineHeight: '1.4'
                        }}>
                          {logContent.parsed.error_summary}
                        </pre>
                      </div>
                    )}
                    
                    {/* Command Executed */}
                    {logContent.parsed?.command && (
                      <div style={{ 
                        marginBottom: '15px', 
                        padding: '10px', 
                        backgroundColor: '#f3e5f5', 
                        borderRadius: '4px' 
                      }}>
                        <strong style={{ color: '#7b1fa2' }}>🔧 Command Executed:</strong>
                        <pre style={{ 
                          whiteSpace: 'pre-wrap', 
                          margin: '8px 0 0 0', 
                          fontFamily: 'monospace', 
                          fontSize: '12px' 
                        }}>
                          {logContent.parsed.command}
                        </pre>
                      </div>
                    )}
                    
                    {/* Return Code */}
                    {logContent.parsed?.return_code && (
                      <div style={{ 
                        marginBottom: '15px', 
                        padding: '10px', 
                        backgroundColor: logContent.parsed.return_code === '0' ? '#e8f5e8' : '#ffebee', 
                        borderRadius: '4px' 
                      }}>
                        <strong style={{ color: logContent.parsed.return_code === '0' ? '#2e7d32' : '#c62828' }}>
                          🔢 Return Code: {logContent.parsed.return_code}
                        </strong>
                      </div>
                    )}
                    
                    {/* STDERR Content */}
                    {logContent.parsed?.stderr && logContent.parsed.stderr !== "[No stderr output]" && (
                      <div style={{ 
                        marginBottom: '15px', 
                        padding: '15px', 
                        backgroundColor: '#ffebee', 
                        borderRadius: '4px',
                        maxHeight: '200px',
                        overflowY: 'auto'
                      }}>
                        <strong style={{ color: '#c62828' }}>❌ Error Output (STDERR):</strong>
                        <pre style={{ 
                          whiteSpace: 'pre-wrap', 
                          margin: '8px 0 0 0', 
                          fontFamily: 'monospace', 
                          fontSize: '12px',
                          lineHeight: '1.4'
                        }}>
                          {logContent.parsed.stderr}
                        </pre>
                      </div>
                    )}
                    
                    {/* STDOUT Content (collapsed by default) */}
                    {logContent.parsed?.stdout && logContent.parsed.stdout !== "[No stdout output]" && (
                      <div style={{ marginBottom: '15px' }}>
                        <div 
                          className="error-collapsible"
                          onClick={() => setShowFullLog(!showFullLog)}
                          style={{ 
                            padding: '10px', 
                            backgroundColor: '#e3f2fd', 
                            borderRadius: '4px',
                            cursor: 'pointer'
                          }}
                        >
                          <strong style={{ color: '#1976d2' }}>
                            {showFullLog ? '▼' : '▶'} 📄 Standard Output (STDOUT)
                          </strong>
                        </div>
                        {showFullLog && (
                          <div style={{ 
                            padding: '15px', 
                            backgroundColor: '#f8f8f8', 
                            borderRadius: '0 0 4px 4px',
                            maxHeight: '300px',
                            overflowY: 'auto'
                          }}>
                            <pre style={{ 
                              whiteSpace: 'pre-wrap', 
                              margin: 0, 
                              fontFamily: 'monospace', 
                              fontSize: '12px',
                              lineHeight: '1.4'
                            }}>
                              {logContent.parsed.stdout}
                            </pre>
                          </div>
                        )}
                      </div>
                    )}
                    
                    {/* Full Log File Access */}
                    <div style={{ 
                      borderTop: '1px solid #ddd', 
                      paddingTop: '15px', 
                      marginTop: '15px' 
                    }}>
                      <strong>📋 Log File: {logContent.filename}</strong>
                      <div style={{ marginTop: '8px', fontSize: '12px', color: '#666' }}>
                        Size: {(logContent.size / 1024).toFixed(1)} KB
                      </div>
                      <div style={{ marginTop: '8px' }}>
                        <a 
                          href={`${API_BASE}/paper/${selectedPaper.id}/download-log?filename=${encodeURIComponent(logContent.filename)}`}
                          download
                          style={{ 
                            color: '#2196f3', 
                            textDecoration: 'none', 
                            fontSize: '12px',
                            padding: '4px 8px',
                            backgroundColor: '#e3f2fd',
                            borderRadius: '3px',
                            border: '1px solid #2196f3',
                            marginRight: '10px'
                          }}
                        >
                          📥 Download Full Log
                        </a>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div style={{ marginTop: '10px', color: '#666', fontStyle: 'italic' }}>
                    No detailed log information available
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="App">
      <header className="App-header">
        <h1>📄 Paper2Code Service</h1>
        <div className="stats">
          <span>Total: {stats.total || 0}</span>
          <span style={{color: '#9e9e9e'}}>Pending: {stats.pending || 0}</span>
          <span style={{color: '#ff9800'}}>Processing: {stats.processing || 0}</span>
          <span style={{color: '#4caf50'}}>Completed: {stats.completed || 0}</span>
          <span style={{color: '#f44336'}}>Failed: {stats.failed || 0}</span>
        </div>
      </header>

      <div className="container">
        <div className="upload-section">
          <div {...getRootProps()} className={`dropzone ${isDragActive ? 'active' : ''}`}>
            <input {...getInputProps()} />
            {uploading ? (
              <p>Uploading...</p>
            ) : isDragActive ? (
              <p>Drop the PDF files here...</p>
            ) : (
              <p>Drag & drop PDF files here, or click to select files</p>
            )}
          </div>
        </div>

        <div className="filter-section">
          <input
            type="text"
            placeholder="Search papers..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="search-input"
          />
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="status-filter"
          >
            <option value="">All Status</option>
            <option value="pending">Pending</option>
            <option value="processing">Processing</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
          </select>
        </div>

        <div className="main-content">
          <div className="papers-list">
            <h2>Papers</h2>
            {papers.map(paper => (
              <div
                key={paper.id}
                className={`paper-item ${selectedPaper?.id === paper.id ? 'selected' : ''}`}
                onClick={() => viewPaperDetails(paper.id)}
              >
                <div className="paper-title">{paper.title}</div>
                <div className="paper-meta">
                  <span className="status" style={{color: getStatusColor(paper.status)}}>
                    {paper.status}
                  </span>
                  <span className="upload-time">
                    {new Date(paper.upload_time).toLocaleDateString()}
                  </span>
                  <button 
                    className="delete-btn"
                    onClick={(e) => deletePaper(paper.id, paper.title, e)}
                    title="Delete paper and all associated files"
                  >
                    🗑️
                  </button>
                </div>
              </div>
            ))}
          </div>

          {selectedPaper && (
            <div className="paper-details">
              <h2>{selectedPaper.title}</h2>
              <div className="detail-info">
                <p><strong>Status:</strong> <span style={{color: getStatusColor(selectedPaper.status)}}>{selectedPaper.status}</span></p>
                <p><strong>Filename:</strong> {selectedPaper.filename}</p>
                <p><strong>Upload Time:</strong> {new Date(selectedPaper.upload_time).toLocaleString()}</p>
                {selectedPaper.processing_time && (
                  <p><strong>Processing Time:</strong> {selectedPaper.processing_time}s</p>
                )}
                {selectedPaper.error_message && (
                  <>
                    <p className="error"><strong>Status:</strong> Task Failed</p>
                    {renderErrorDetails(selectedPaper.error_message)}
                  </>
                )}
              </div>

              <div className="actions">
                <button
                  className="btn"
                  onClick={togglePdfPreview}
                  style={{background: '#2196f3', color: 'white', border: 'none'}}
                >
                  {showPdfPreview ? 'Hide PDF Preview' : 'Preview PDF'}
                </button>
                <a
                  href={`${API_BASE}/paper/${selectedPaper.id}/download`}
                  download
                  className="btn"
                >
                  Download PDF
                </a>
                {selectedPaper.status === 'completed' && (
                  <a
                    href={`${API_BASE}/paper/${selectedPaper.id}/download-code`}
                    download
                    className="btn btn-primary"
                  >
                    Download Code
                  </a>
                )}
                <button
                  className="btn"
                  style={{background: '#ff4444', color: 'white', border: 'none'}}
                  onClick={(e) => deletePaper(selectedPaper.id, selectedPaper.title, e)}
                >
                  Delete Paper
                </button>
              </div>

              {showPdfPreview && (
                <div className="pdf-preview">
                  <div className="pdf-controls">
                    <button 
                      onClick={goToPrevPage} 
                      disabled={pdfState.pageNumber <= 1}
                      className="pdf-nav-button"
                    >
                      ◀ Previous
                    </button>
                    <span className="pdf-page-info">
                      Page {pdfState.pageNumber} of {pdfState.numPages || '?'}
                    </span>
                    <button 
                      onClick={goToNextPage} 
                      disabled={!pdfState.numPages || pdfState.pageNumber >= pdfState.numPages}
                      className="pdf-nav-button"
                    >
                      Next ▶
                    </button>
                  </div>
                  <div className="pdf-viewer">
                    <Document
                      file={`${API_BASE}/paper/${selectedPaper.id}/preview`}
                      onLoadSuccess={onDocumentLoadSuccess}
                      onLoadError={onDocumentLoadError}
                      loading={<div>Loading PDF...</div>}
                      error={<div>Error loading PDF. Please try downloading instead.</div>}
                    >
                      <Page 
                        pageNumber={pdfState.pageNumber}
                        width={800}
                        renderTextLayer={false}
                        renderAnnotationLayer={false}
                      />
                    </Document>
                  </div>
                </div>
              )}

              {selectedPaper.code_files && selectedPaper.code_files.length > 0 && (
                <div className="code-section">
                  <h3>Generated Code Files</h3>
                  <div className="file-list">
                    {selectedPaper.code_files.map(file => (
                      <div
                        key={file}
                        className={`file-item ${selectedFile === file ? 'selected' : ''}`}
                        data-extension={getFileExtension(file)}
                        onClick={() => viewCodeFile(selectedPaper.id, file)}
                      >
                        {file}
                      </div>
                    ))}
                  </div>
                  {(codeContent || (selectedFile && ['png', 'jpg', 'jpeg', 'gif', 'svg', 'bmp', 'webp'].includes(selectedFile.split('.').pop().toLowerCase()))) && (
                    <div className="code-viewer">
                      <h4>{selectedFile}</h4>
                      {renderCodeContent(codeContent, selectedFile)}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default App;