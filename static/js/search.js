/**
 * Search page JavaScript for YouTube Channel Finder
 */

document.addEventListener('DOMContentLoaded', function() {
    const regionSelect = document.getElementById('region');
    const languageSelect = document.getElementById('language');
    const daysSelect = document.getElementById('days_before');
    const searchForm = document.getElementById('searchForm');
    const searchButton = document.getElementById('searchButton');
    const keywordInput = document.getElementById('keyword');
    const keywordPreview = document.getElementById('keywordPreview');
    
    if (!regionSelect || !languageSelect || !daysSelect || !keywordInput) return;

    // Keyword input handling
    keywordInput.addEventListener('input', function(e) {
        const input = e.target.value.trim();
        const tagsContainer = keywordPreview.querySelector('.keyword-tags');
        
        if (input.includes(',')) {
            const keywords = input.split(',')
                .map(k => k.trim())
                .filter(k => k.length > 0);
            
            if (keywords.length > 1) {
                keywordPreview.classList.remove('d-none');
                tagsContainer.innerHTML = keywords
                    .map(k => `<span class="badge bg-primary me-1">${k}</span>`)
                    .join('');
                return;
            }
        }
        
        keywordPreview.classList.add('d-none');
        tagsContainer.innerHTML = '';
    });

    // Initialize Select2 for all selects
    $(languageSelect).select2({
        placeholder: 'Select language...',
        allowClear: true,
        width: '100%',
        dropdownParent: $(searchForm)
    });

    $(regionSelect).select2({
        placeholder: 'Select regions...',
        allowClear: true,
        width: '100%',
        dropdownParent: $(searchForm)
    });

    $(daysSelect).select2({
        placeholder: 'Select days...',
        allowClear: true,
        width: '100%',
        dropdownParent: $(searchForm)
    });

    // Handle language change event
    $(languageSelect).on('change', function() {
        const langCode = this.value;
        
        // Get regions for selected language
        const languageRegions = getRegionsForLanguage(langCode);
        
        // Update Select2 options
        $(regionSelect).empty();
        $(regionSelect).append(new Option('All Regions', '', true, true));
        
        languageRegions.forEach(region => {
            $(regionSelect).append(new Option(region.name, region.code));
        });
        
        // Enable/disable based on language selection
        $(regionSelect).prop('disabled', !langCode).trigger('change');
    });

    // Helper function to get regions for language
    function getRegionsForLanguage(langCode) {
        const languageRegionMap = {
            'en': [
                {code: 'US', name: 'United States'},
                {code: 'CA', name: 'Canada'},
                {code: 'GB', name: 'United Kingdom'},
                {code: 'AU', name: 'Australia'}
            ],
            'es': [
                {code: 'MX', name: 'Mexico'},
                {code: 'ES', name: 'Spain'},
                {code: 'AR', name: 'Argentina'},
                {code: 'CL', name: 'Chile'},
                {code: 'CO', name: 'Colombia'},
                {code: 'PE', name: 'Peru'},
                {code: 'EC', name: 'Ecuador'},
                {code: 'VE', name: 'Venezuela'}
            ],
            'fr': [
                {code: 'FR', name: 'France'},
                {code: 'CA', name: 'Canada - Quebec'},
                {code: 'BE', name: 'Belgium'},
                {code: 'CH', name: 'Switzerland'}
            ],
            'de': [
                {code: 'DE', name: 'Germany'},
                {code: 'AT', name: 'Austria'},
                {code: 'CH', name: 'Switzerland'}
            ],
            'pt': [
                {code: 'BR', name: 'Brazil'},
                {code: 'PT', name: 'Portugal'},
                {code: 'AO', name: 'Angola'},
                {code: 'MZ', name: 'Mozambique'}
            ],
            'ta': [
                {code: 'IN', name: 'India'}
            ],
            'te': [
                {code: 'IN', name: 'India'}
            ],
            'ml': [
                {code: 'IN', name: 'India'}
            ],
            'kn': [
                {code: 'IN', name: 'India'}
            ]
        };
        
        return languageRegionMap[langCode] || [];
    }

    // Handle form submission
    searchForm.addEventListener('submit', function() {
        const searchButton = document.getElementById('searchButton');
        searchButton.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Searching...';
        searchButton.disabled = true;
    });
});
