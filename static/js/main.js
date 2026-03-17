/**
 * Main JavaScript file for YouTube Channel Finder
 */

// Wait for the DOM to be fully loaded
document.addEventListener('DOMContentLoaded', function() {
    // Initialize tooltips
    initTooltips();
    
    // Initialize popovers
    initPopovers();
    
    // Initialize form validation
    initFormValidation();
    
    // Initialize auto-dismissing alerts
    initAlertDismiss();
    
    // Initialize channel filter form
    initChannelFilter();
    
    // Initialize campaign stage cards
    initCampaignStageCards();

    // Initialize theme
    initTheme();

    // Initialize tag filter functionality
    initTagFilter();

    // Setup campaign stage handlers
    setupCampaignStageHandlers();
});

/**
 * Initialize theme settings
 */
function initTheme() {
    console.log('Theme initialization running');
    const themeToggle = document.querySelector('.theme-toggle');
    if (!themeToggle) {
        console.log('Theme toggle not found');
        return;
    }

    // Check for saved theme preference or system preference
    const savedTheme = localStorage.getItem('theme');
    const systemPrefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    
    // Set initial theme
    const initialTheme = savedTheme || (systemPrefersDark ? 'dark' : 'light');
    console.log('Setting initial theme:', initialTheme);
    setTheme(initialTheme);

    // Add click event to toggle button
    themeToggle.addEventListener('click', toggleTheme);
}

/**
 * Toggle between light and dark themes
 */
function toggleTheme() {
    const currentTheme = document.documentElement.getAttribute('data-theme');
    const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
    setTheme(newTheme);
}

/**
 * Set the theme and update UI
 * @param {string} theme - 'light' or 'dark'
 */
function setTheme(theme) {
    // Set theme on document element
    document.documentElement.setAttribute('data-theme', theme);
    
    // Save preference to localStorage
    localStorage.setItem('theme', theme);
    
    // Update toggle button icon
    updateThemeIcon(theme);
}

/**
 * Update theme toggle button icon
 * @param {string} theme - Current theme
 */
function updateThemeIcon(theme) {
    const themeToggle = document.querySelector('.theme-toggle');
    if (!themeToggle) return;
    
    const icon = themeToggle.querySelector('i');
    if (icon) {
        icon.className = theme === 'dark' ? 'fas fa-sun' : 'fas fa-moon';
        themeToggle.setAttribute('title', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    }
}

/**
 * Initialize Bootstrap tooltips
 */
function initTooltips() {
    const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
    tooltipTriggerList.map(function(tooltipTriggerEl) {
        return new bootstrap.Tooltip(tooltipTriggerEl);
    });
}

/**
 * Initialize Bootstrap popovers
 */
function initPopovers() {
    const popoverTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="popover"]'));
    popoverTriggerList.map(function(popoverTriggerEl) {
        return new bootstrap.Popover(popoverTriggerEl);
    });
}

/**
 * Initialize form validation
 */
function initFormValidation() {
    // Get all forms with the 'needs-validation' class
    const forms = document.querySelectorAll('.needs-validation');
    
    // Loop over them and prevent submission
    Array.from(forms).forEach(form => {
        form.addEventListener('submit', event => {
            if (!form.checkValidity()) {
                event.preventDefault();
                event.stopPropagation();
            }
            
            form.classList.add('was-validated');
        }, false);
    });
}

/**
 * Initialize auto-dismissing alerts
 */
function initAlertDismiss() {
    // Auto-dismiss alerts after 5 seconds
    const alerts = document.querySelectorAll('.alert:not(.alert-permanent)');
    alerts.forEach(alert => {
        setTimeout(() => {
            const bsAlert = new bootstrap.Alert(alert);
            bsAlert.close();
        }, 15000);
    });
}

/**
 * Initialize channel filter form
 */
function initChannelFilter() {
    const filterForm = document.getElementById('channel-filter-form');
    if (!filterForm) return;
    
    // Toggle advanced filters
    const advancedToggle = document.getElementById('advanced-filters-toggle');
    const advancedFilters = document.getElementById('advanced-filters');
    
    if (advancedToggle && advancedFilters) {
        advancedToggle.addEventListener('click', function(e) {
            e.preventDefault();
            advancedFilters.classList.toggle('d-none');
            
            // Update toggle text
            if (advancedFilters.classList.contains('d-none')) {
                advancedToggle.innerHTML = '<i class="fas fa-chevron-down me-1"></i>Show Advanced Filters';
            } else {
                advancedToggle.innerHTML = '<i class="fas fa-chevron-up me-1"></i>Hide Advanced Filters';
            }
        });
    }
    
    // Reset filters button
    const resetButton = document.getElementById('reset-filters');
    if (resetButton) {
        resetButton.addEventListener('click', function(e) {
            e.preventDefault();
            
            // Reset all form inputs
            const inputs = filterForm.querySelectorAll('input, select');
            inputs.forEach(input => {
                if (input.type === 'checkbox') {
                    input.checked = false;
                } else {
                    input.value = '';
                }
            });
            
            // Submit the form
            filterForm.submit();
        });
    }
}

/**
 * Initialize campaign stage cards
 */
function initCampaignStageCards() {
    const stageCards = document.querySelectorAll('.stage-card');
    if (!stageCards.length) return;
    
    stageCards.forEach(card => {
        card.addEventListener('click', function() {
            const channelId = this.getAttribute('data-channel-id');
            const campaignId = this.getAttribute('data-campaign-id');
            
            if (channelId && campaignId) {
                window.location.href = `/campaigns/${campaignId}/channels/${channelId}/update/`;
            }
        });
    });
}

/**
 * Format number with commas
 * @param {number} num - Number to format
 * @returns {string} Formatted number
 */
function formatNumber(num) {
    return num.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/**
 * Format date to locale string
 * @param {string} dateString - ISO date string
 * @returns {string} Formatted date
 */
function formatDate(dateString) {
    const date = new Date(dateString);
    return date.toLocaleDateString();
}

/**
 * Copy text to clipboard
 * @param {string} text - Text to copy
 */
function copyToClipboard(text) {
    navigator.clipboard.writeText(text).then(
        function() {
            // Show success message
            const toast = new bootstrap.Toast(document.getElementById('clipboard-toast'));
            toast.show();
        },
        function(err) {
            console.error('Could not copy text: ', err);
        }
    );
}

/**
 * Confirm action with modal
 * @param {string} message - Confirmation message
 * @param {function} callback - Function to call if confirmed
 */
function confirmAction(message, callback) {
    const confirmModal = document.getElementById('confirm-modal');
    const confirmMessage = document.getElementById('confirm-message');
    const confirmButton = document.getElementById('confirm-button');
    
    if (confirmModal && confirmMessage && confirmButton) {
        // Set message
        confirmMessage.textContent = message;
        
        // Set up confirm button
        confirmButton.onclick = function() {
            callback();
            const modal = bootstrap.Modal.getInstance(confirmModal);
            modal.hide();
        };
        
        // Show modal
        const modal = new bootstrap.Modal(confirmModal);
        modal.show();
    } else {
        // Fallback to browser confirm
        if (confirm(message)) {
            callback();
        }
    }
}

/**
 * Initialize tag filter functionality
 */
function initTagFilter() {
    const tagsFilter = document.getElementById('tags-filter');
    if (tagsFilter) {
        // Remove the automatic form submission
        // The form will now only submit when the Apply Filters button is clicked
    }
}

/**
 * Setup handlers for campaign stage changes
 */
function setupCampaignStageHandlers() {
    const campaignStageSelect = document.getElementById('campaign-stage');
    const dealTypeSelect = document.getElementById('deal-type');
    
    if (campaignStageSelect) {
        campaignStageSelect.addEventListener('change', toggleStageFields);
    }

    if (dealTypeSelect) {
        dealTypeSelect.addEventListener('change', function() {
            const selectedType = this.value;
            const slabContainer = document.getElementById('slab-structure-container');
            const affiliateContainer = document.getElementById('affiliate-commission-container');
            const guaranteedAmountContainer = document.getElementById('guaranteed-amount').closest('.mb-3');
            
            // Hide all containers initially
            slabContainer.style.display = 'none';
            affiliateContainer.style.display = 'none';
            guaranteedAmountContainer.style.display = 'none';
            
            // Show fields based on deal type
            if (selectedType) {
                // Show guaranteed amount for all deal types
                guaranteedAmountContainer.style.display = 'block';
                
                // Show slab structure for Slab types
                if (selectedType.includes('Slab')) {
                    slabContainer.style.display = 'block';
                }
                
                // Show affiliate commission for Affiliate types
                if (selectedType.includes('Affiliate')) {
                    affiliateContainer.style.display = 'block';
                }
            }
        });
    }
}

/**
 * Toggle visibility of stage-specific fields
 */
function toggleStageFields() {
    const stage = document.getElementById('campaign-stage').value;
    const stageFieldsContainer = document.querySelector('.stage-fields-container');
    
    // Hide all stage fields first
    Array.from(stageFieldsContainer.children).forEach(el => {
        if (el.classList.contains('stage-fields')) {
            el.style.display = 'none';
        }
    });
    
    // Show fields for the selected stage
    const stageFields = document.getElementById(`${stage.toLowerCase()}-stage-fields`);
    if (stageFields) {
        stageFields.style.display = 'block';
    }
}

/**
 * Populate stage-specific fields with data
 */
function populateStageFields(data) {
    if (!data) return;
    
    // Populate onboarding stage fields
    if (data.stage === 'Onboarding') {
        const onboardingDate = document.getElementById('onboarding-date');
        const dealType = document.getElementById('deal-type');
        const dealStage = document.getElementById('deal-stage');
        const guaranteedAmount = document.getElementById('guaranteed-amount');
        const slabStructure = document.getElementById('slab-structure');
        const affiliateCommission = document.getElementById('affiliate-commission');
        
        if (onboardingDate) onboardingDate.value = data.onboarding_date || '';
        if (dealType) {
            dealType.value = data.deal_type || '';
            dealType.dispatchEvent(new Event('change')); // Trigger change to show/hide fields
        }
        if (dealStage) dealStage.value = data.deal_stage || 'Accepted'; // Set default to Accepted if not specified
        if (guaranteedAmount) guaranteedAmount.value = data.guaranteed_amount || '';
        if (slabStructure && data.slab_structure) {
            try {
                slabStructure.value = JSON.stringify(data.slab_structure, null, 2);
            } catch (e) {
                console.error('Error parsing slab structure:', e);
                slabStructure.value = '';
            }
        }
        if (affiliateCommission) affiliateCommission.value = data.affiliate_commission || '';
    }
}


